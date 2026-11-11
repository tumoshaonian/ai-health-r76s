package com.familyhealth.edge.core;
import com.google.gson.*;
import org.junit.*;
import java.nio.file.*;
import java.util.*;
import static org.junit.Assert.*;

public class ReportContractTest {
    private Path file;private Sql sql;private EdgeStore store;private Capture capture;private EdgeApi api;private String admin,member,viewer;private final long now=1800000000000L;
    @Before public void open() throws Exception{file=Files.createTempFile("report-contract-", ".db");sql=new EdgeStoreTest.JdbcSql(file);store=new EdgeStore(sql,new AesPayloadCipher(new javax.crypto.spec.SecretKeySpec(new byte[32],"AES")),()->now);capture=new Capture(store);api=new EdgeApi(store,capture);admin=store.createSession("admin",List.of());member=store.createMember("原姓名").get("member_id").getAsString();viewer=store.createSession("viewer",List.of(member));store.device("watch","表");store.bind("watch",member);}
    @After public void close() throws Exception{sql.close();Files.deleteIfExists(file);}
    private EdgeApi.Reply call(String method,String path,String token,String body){return api.dispatch(method,path,Map.of("authorization","Bearer "+token),body);}
    private JsonObject data(EdgeApi.Reply reply,int status){assertEquals(reply.body.toString(),status,reply.status);return reply.body.getAsJsonObject("data");}
    private void reading(){store.save(new HeartSample("watch","saved",now,72,"device"),true);}
    private void engine(){api.setAnalysis(input->{JsonObject r=JsonParser.parseString("{\"rule_version\":\"fixture-original-engine\",\"attention_level\":\"ATTENTION\",\"measurements\":[{\"metric\":\"heart_rate\",\"value\":72,\"unit\":\"bpm\",\"measured_at\":\"2027-01-15T08:00:00Z\",\"triggers\":[{\"code\":\"PERSONAL_TREND_CHANGE\",\"level\":\"ATTENTION\"}],\"warnings\":[]}],\"diagnosis\":null,\"disease_probability\":null,\"disclaimer\":\"健康管理提示\"}").getAsJsonObject();return r;});}
    @Test public void reportUsesSelectedMembersProfileHistoryThresholdsAndConfirmedTimeWindow() {
        reading();store.save(new HeartSample("watch","outside",now-86400000,60,"device"),true,member);capture.receive(new HeartSample("watch","not-confirmed",now,90,"device"));
        data(call("PATCH","/v1/members/"+member,admin,"{\"age\":68,\"medical_history\":\"自述病史\"}"),200);
        data(call("POST","/v1/members/"+member+"/medical-history",admin,"{\"name\":\"用户病史条目\"}"),201);
        data(call("PATCH","/v1/members/"+member+"/thresholds",admin,"{\"confirmed\":true,\"metrics\":{\"heart_rate\":{\"min\":50,\"max\":100}}}"),200);
        api.setAnalysis(input->{assertEquals(member,input.get("member_id").getAsString());assertEquals(68,input.getAsJsonObject("profile").get("age").getAsInt());assertEquals(2,input.getAsJsonArray("medical_history").size());assertEquals(100,input.getAsJsonObject("thresholds").getAsJsonObject("metrics").getAsJsonObject("heart_rate").get("max").getAsInt());assertEquals(1,input.getAsJsonArray("records").size());assertEquals(72,input.getAsJsonArray("records").get(0).getAsJsonObject().get("value").getAsInt());return JsonParser.parseString("{\"rule_version\":\"original\",\"measurements\":[],\"diagnosis\":null}").getAsJsonObject();});
        JsonObject report=data(call("POST","/v1/members/"+member+"/reports",viewer,"{\"from\":\""+EdgeStore.instant(now-1000)+"\",\"to\":\""+EdgeStore.instant(now)+"\",\"type\":\"weekly\"}"),201);
        assertEquals(1,report.getAsJsonObject("data_quality").get("record_count").getAsInt());assertEquals("complete",report.get("status").getAsString());
    }
    @Test public void reportIsAnImmutablePersistedSnapshotAndListLatestDoesNotReevaluate() {
        reading();engine();JsonObject report=data(call("POST","/v1/members/"+member+"/reports",viewer,"{}"),201);String id=report.get("report_id").getAsString();
        data(call("PATCH","/v1/members/"+member,admin,"{\"name\":\"新姓名\"}"),200);api.setAnalysis(input->{throw new AssertionError("reading a saved report must not analyze again");});
        EdgeApi reopened=new EdgeApi(new EdgeStore(sql,new AesPayloadCipher(new javax.crypto.spec.SecretKeySpec(new byte[32],"AES")),()->now),capture);
        JsonObject saved=data(reopened.dispatch("GET","/v1/reports/"+id,Map.of("authorization","Bearer "+viewer),""),200);
        assertEquals("原姓名",saved.getAsJsonObject("profile").get("name").getAsString());assertTrue(saved.get("overall_score").isJsonNull());assertTrue(saved.has("suggestions"));assertTrue(saved.getAsJsonObject("analysis").get("diagnosis").isJsonNull());
        assertEquals(1,data(call("GET","/v1/members/"+member+"/reports?latest=true",viewer,""),200).getAsJsonArray("items").size());
        assertEquals(0,data(call("GET","/v1/members/"+member+"/reports?type=monthly",viewer,""),200).getAsJsonArray("items").size());
    }
    @Test public void missingDataOrUnavailableEngineDoesNotProduceAReport() {
        engine();assertEquals(409,call("POST","/v1/members/"+member+"/reports",viewer,"{}").status);
        reading();api.setAnalysis(null);assertEquals(503,call("POST","/v1/members/"+member+"/reports",viewer,"{}").status);
        assertEquals(0,data(call("GET","/v1/members/"+member+"/reports",viewer,""),200).getAsJsonArray("items").size());
        assertEquals(400,call("POST","/v1/members/"+member+"/reports",viewer,"{\"type\":\"made-up\"}").status);
    }
    @Test public void ruleAlertsDeduplicateAcrossReportsAndProcessingPersistsActor() {
        reading();engine();data(call("POST","/v1/members/"+member+"/reports",viewer,"{}"),201);data(call("POST","/v1/members/"+member+"/reports",viewer,"{}"),201);
        JsonArray alerts=data(call("GET","/v1/alerts?status=active",viewer,""),200).getAsJsonArray("items");assertEquals(1,alerts.size());String id=alerts.get(0).getAsJsonObject().get("alert_id").getAsString();
        JsonObject acted=data(call("POST","/v1/alerts/"+id+"/action",viewer,"{\"action\":\"ignore\"}"),200);
        assertEquals("ignored",acted.get("status").getAsString());assertTrue(acted.has("acted_by"));
        assertEquals(0,data(call("GET","/v1/alerts?status=active",admin,""),200).getAsJsonArray("items").size());
        assertEquals(1,data(call("GET","/v1/alerts?status=ignored",admin,""),200).getAsJsonArray("items").size());
        assertEquals(400,call("POST","/v1/alerts/"+id+"/action",viewer,"{\"action\":\"erase\"}").status);
    }
    @Test public void thresholdsRequireAdminConfirmationAndResetToUnconfiguredNotInventedDefaults() {
        new FamilyService(store).setMemberRole(member,"member");
        assertEquals(403,call("PATCH","/v1/members/"+member+"/thresholds",viewer,"{\"confirmed\":true,\"metrics\":{}}").status);
        assertEquals(400,call("PATCH","/v1/members/"+member+"/thresholds",admin,"{\"confirmed\":true,\"metrics\":{\"heart_rate\":{\"min\":100,\"max\":50}}}").status);
        assertEquals(400,call("PATCH","/v1/members/"+member+"/thresholds",admin,"{\"metrics\":{}}").status);
        JsonObject result=data(call("POST","/v1/members/"+member+"/thresholds/reset",admin,"{\"confirmed\":true}"),200);
        assertTrue(result.getAsJsonObject("metrics").entrySet().isEmpty());
    }
    @Test public void reportHistoryFiltersGenerationTimeWithoutReanalysis() {
        reading();engine();data(call("POST","/v1/members/"+member+"/reports",viewer,"{}"),201);
        assertEquals(0,data(call("GET","/v1/members/"+member+"/reports?from="+EdgeStore.instant(now+1000),viewer,""),200).getAsJsonArray("items").size());
        assertEquals(0,data(call("GET","/v1/members/"+member+"/reports?to="+EdgeStore.instant(now-1000),viewer,""),200).getAsJsonArray("items").size());
        assertEquals(1,data(call("GET","/v1/members/"+member+"/reports?from="+EdgeStore.instant(now)+"&to="+EdgeStore.instant(now),viewer,""),200).getAsJsonArray("items").size());
        assertEquals(400,call("GET","/v1/members/"+member+"/reports?from=bad",viewer,"").status);
    }
    @Test public void oldPageSpecificViewsAreRemovedInsteadOfPublishingASecondAnalysisApi() {
        reading();engine();
        for(String suffix:List.of("summary","trends","analysis"))assertEquals("retired endpoint "+suffix,404,call("GET","/v1/members/"+member+"/"+suffix,admin,"").status);
        assertEquals(404,call("GET","/v1/no-such-route",viewer,"").status);
    }
    @Test public void storageFailureDuringAlertsRollsBackReportInsteadOfLeavingACompletedGhostReport() {
        reading();Sql real=sql;
        Sql failing=new Sql(){
            public int execute(String statement,Object... args){if(statement.startsWith("INSERT OR REPLACE INTO documents")&&args[0].equals("alert"))throw new IllegalStateException("injected disk write failure");return real.execute(statement,args);}
            public List<Map<String,Object>> query(String statement,Object... args){return real.query(statement,args);}
            public <T>T transaction(java.util.concurrent.Callable<T> operation){return real.transaction(operation);}
            public void close(){}
        };
        EdgeStore wrapped=new EdgeStore(failing,new AesPayloadCipher(new javax.crypto.spec.SecretKeySpec(new byte[32],"AES")),()->now);
        api=new EdgeApi(wrapped,new Capture(wrapped));engine();
        assertEquals(503,call("POST","/v1/members/"+member+"/reports",viewer,"{}").status);
        assertEquals(0,data(call("GET","/v1/members/"+member+"/reports",viewer,""),200).getAsJsonArray("items").size());
        assertEquals(0,data(call("GET","/v1/alerts",viewer,""),200).getAsJsonArray("items").size());
    }
}
