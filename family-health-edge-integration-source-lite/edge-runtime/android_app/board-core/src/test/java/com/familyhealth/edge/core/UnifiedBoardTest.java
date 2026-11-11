package com.familyhealth.edge.core;

import com.google.gson.*;
import org.junit.*;
import java.nio.file.*;
import java.util.*;
import static org.junit.Assert.*;

/** Regressions: multi-metric SDK data must use the same confirmation/store/API path. */
public class UnifiedBoardTest {
    private Path file; private Sql sql; private EdgeStore store; private Capture capture;
    private final long now=1800000000000L;
    @Before public void open() throws Exception {
        file=Files.createTempFile("unified-board-", ".db"); sql=new EdgeStoreTest.JdbcSql(file);
        store=new EdgeStore(sql,new PayloadCipher(){public String encrypt(String v){return v;}public String decrypt(String v){return v;}},()->now);
        capture=new Capture(store);
    }
    @After public void close() throws Exception {sql.close();Files.deleteIfExists(file);}
    @Test public void sdkMetricsShareConfirmationOwnershipAndPersistenceWithoutHeartOnlyFiltering() {
        String member=store.createMember("甲").get("member_id").getAsString();store.device("watch","表");store.bind("watch",member);
        List<WatchSample> samples=new ArrayList<>();
        samples.addAll(WatchSample.fromSdk("blood","watch",Map.of("data",List.of(Map.of("bloodStartTime",now,"bloodSBP",121,"bloodDBP",81))),now,true));
        samples.addAll(WatchSample.fromSdk("sport","watch",Map.of("sportStartTime",now-1000,"sportEndTime",now,"sportStep",1234,"sportDistance",500,"sportCalorie",36),now,true));
        samples.addAll(WatchSample.fromSdk("sleep","watch",Map.of("startTime",now-3600000,"endTime",now,"deepSleepTotal",600,"lightSleepTotal",2400,"rapidEyeMovementTotal",600),now,true));
        samples.addAll(WatchSample.fromSdk("combined","watch",Map.of("startTime",now,"OOValue",98,"heartValue",72,"bloodSugarValue",0),now,true));
        for(WatchSample sample:samples)capture.receive(sample);
        assertEquals(10,capture.pending().size());assertTrue(store.measurements(member,200,null).isEmpty());
        for(JsonObject pending:capture.pending())capture.confirm(pending.get("pending_id").getAsString(),member);
        for(WatchSample sample:samples)capture.receive(sample);
        assertTrue(capture.pending().isEmpty());assertEquals(10,store.measurements(member,200,null).size());
        List<JsonObject> pressure=store.measurements(member,200,null,"systolic_blood_pressure");
        assertEquals(1,pressure.size());assertEquals(121,pressure.get(0).get("value").getAsInt());assertEquals("mmHg",pressure.get(0).get("unit").getAsString());
        assertEquals(1234,store.measurements(member,1,null,"steps").get(0).get("value").getAsInt());
        EdgeApi api=new EdgeApi(store,capture);String token=store.createSession("admin",List.of());
        EdgeApi.Reply reply=api.dispatch("GET","/v1/members/"+member+"/measurements?metric=blood_oxygen",Map.of("authorization","Bearer "+token),"");
        assertEquals(200,reply.status);assertEquals(98,reply.body.getAsJsonObject("data").getAsJsonArray("items").get(0).getAsJsonObject().get("value").getAsInt());
    }
    @Test public void sdkMissingTimestampAndZeroCombinedValuesKeepRawRecordsWithoutInventingScalarReadings() {
        assertTrue(WatchSample.fromSdk("combined","watch",Map.of("startTime",now,"OOValue",0,"heartValue",0),now,true).get(0).recordOnly);
        assertTrue(WatchSample.fromSdk("blood","watch",Map.of("bloodSBP",120,"bloodDBP",80),now,true).get(0).recordOnly);
        assertEquals(2,WatchSample.fromSdk("blood","watch",Map.of("bloodSBP",120,"bloodDBP",80),now,false).size());
    }
    @Test public void authorizingNowDoesNotAutoSaveAnEarlierSleepOrSportInterval() {
        String member=store.createMember("甲").get("member_id").getAsString();store.device("watch","表");store.bind("watch",member);store.authorizeCapture("watch",true);
        List<WatchSample> samples=WatchSample.fromSdk("sport","watch",Map.of("sportStartTime",now-3600000,"sportEndTime",now,"sportStep",1234),now,true);
        capture.receive(samples.get(0));
        assertEquals(1,capture.pending().size());assertTrue(store.measurements(member,10,null).isEmpty());
    }
    @Test public void reportRouteUsesOnlyConfirmedMemberRecordsAndFailsWhenEngineUnavailable() {
        String a=store.createMember("甲").get("member_id").getAsString(), b=store.createMember("乙").get("member_id").getAsString();
        store.device("watch","表");store.bind("watch",a);
        capture.receive(new HeartSample("watch","pending",now,99,"device"));
        store.save(new HeartSample("watch","saved",now,72,"device"),true);
        EdgeApi api=new EdgeApi(store,capture);
        api.setAnalysis(input->{
            assertEquals(a,input.get("member_id").getAsString());
            assertEquals(1,input.getAsJsonArray("records").size());
            assertEquals(72,input.getAsJsonArray("records").get(0).getAsJsonObject().get("value").getAsInt());
            JsonObject result=new JsonObject();result.addProperty("rule_version","original-dart-engine");result.add("measurements",new JsonArray());return result;
        });
        String viewer=store.createSession("viewer",List.of(a));Map<String,String> headers=Map.of("authorization","Bearer "+viewer);
        assertEquals(201,api.dispatch("POST","/v1/members/"+a+"/reports",headers,"{}").status);
        assertEquals(409,api.dispatch("POST","/v1/members/"+b+"/reports",headers,"{}").status);
        api.setAnalysis(null);
        EdgeApi.Reply unavailable=api.dispatch("POST","/v1/members/"+a+"/reports",headers,"{}");
        assertEquals(503,unavailable.status);assertEquals("ANALYSIS_NOT_READY",unavailable.body.getAsJsonObject("error").get("code").getAsString());
    }
}
