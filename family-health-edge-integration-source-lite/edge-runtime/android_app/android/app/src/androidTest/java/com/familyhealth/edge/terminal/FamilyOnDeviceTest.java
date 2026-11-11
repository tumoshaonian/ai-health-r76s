package com.familyhealth.edge.terminal;
import android.content.*;
import android.test.InstrumentationTestCase;
import com.familyhealth.edge.core.*;
import com.google.gson.*;
import java.io.File;
import java.util.*;

/** Real Android SQLite/Keystore and service-owned original Dart report integration. */
@SuppressWarnings("deprecation")
public class FamilyOnDeviceTest extends InstrumentationTestCase {
    private File file;private Context isolated;private AndroidSql sql;
    @Override protected void setUp() throws Exception {
        super.setUp();Context base=getInstrumentation().getTargetContext();file=new File(base.getCacheDir(),"family-v2-"+UUID.randomUUID()+".db");
        isolated=new ContextWrapper(base){@Override public File getDatabasePath(String ignored){return file;}};sql=new AndroidSql(isolated);
    }
    @Override protected void tearDown() throws Exception{sql.close();file.delete();new File(file+"-wal").delete();new File(file+"-shm").delete();super.tearDown();}
    private JsonObject call(EdgeApi api,String method,String path,String token,String body,int expected){EdgeApi.Reply reply=api.dispatch(method,path,Map.of("authorization","Bearer "+token),body);assertEquals("HTTP "+reply.status+" "+(reply.body.has("error")?reply.body.get("error"):""),expected,reply.status);return reply.body.getAsJsonObject("data");}
    public void testUpgradeKeepsEncryptedRecordsAndOldIdentityCannotUndoRoleChanges() {
        BoardKeys keys=new BoardKeys();EdgeStore old=new EdgeStore(sql,keys.cipher(),System::currentTimeMillis);
        String member=old.createMember("Android迁移测试").get("member_id").getAsString();old.device("test-watch","表");old.bind("test-watch",member);old.save(new HeartSample("test-watch","before-upgrade",System.currentTimeMillis(),72,"device"),true);
        String owner=old.createSession("admin",List.of());String legacy="android-legacy-session-token-000000000";
        sql.execute("UPDATE board_meta SET value='1' WHERE key='schema_version'");
        sql.execute("INSERT INTO sessions(hash,payload,expires_at) VALUES(?,?,?)",EdgeStore.sha256(legacy),keys.cipher().encrypt("{\"role\":\"admin\",\"member_ids\":[\""+member+"\"]}"),System.currentTimeMillis()+86400000);
        sql.close();sql=new AndroidSql(isolated);EdgeStore migrated=new EdgeStore(sql,new BoardKeys().cipher(),System::currentTimeMillis);EdgeApi api=new EdgeApi(migrated,new Capture(migrated));
        call(api,"PATCH","/v1/members/"+member+"/role",owner,"{\"role\":\"member\"}",200);
        assertEquals("member",call(api,"GET","/v1/me",legacy,"",200).get("role").getAsString());
        assertEquals(72,migrated.measurements(member,10,null).get(0).get("value").getAsInt());
        assertFalse(((String)sql.query("SELECT payload FROM measurements LIMIT 1").get(0).get("payload")).contains("heart_rate"));
    }
    public void testOriginalDartGeneratesPersistentReportAndDeduplicatedRuleAlerts() throws Exception {
        EdgeStore store=new EdgeStore(sql,new BoardKeys().cipher(),System::currentTimeMillis);Capture capture=new Capture(store);EdgeApi api=new EdgeApi(store,capture);String token=store.createSession("admin",List.of());
        String member=store.createMember("Android报告测试").get("member_id").getAsString();store.device("test-watch","表");store.bind("test-watch",member);
        store.save(new HeartSample("test-watch","confirmed",System.currentTimeMillis(),100,"device"),true);
        call(api,"PATCH","/v1/members/"+member+"/thresholds",token,"{\"confirmed\":true,\"metrics\":{\"heart_rate\":{\"min\":50,\"max\":90}}}",200);
        DartAnalysis engine=new DartAnalysis(isolated);engine.start();
        try{
            boolean ready=false;for(int i=0;i<120;i++){try{engine.evaluate(store.analysisInput(member));ready=true;break;}catch(ApiError error){if(!error.code.equals("ANALYSIS_NOT_READY"))throw error;Thread.sleep(250);}}
            assertTrue("original Dart worker ready",ready);api.setAnalysis(engine);
            JsonObject report=call(api,"POST","/v1/members/"+member+"/reports",token,"{}",201);
            assertEquals("ATTENTION",report.getAsJsonObject("analysis").get("attention_level").getAsString());assertTrue(report.get("overall_score").isJsonNull());
            call(api,"POST","/v1/members/"+member+"/reports",token,"{}",201);
            JsonArray alerts=call(api,"GET","/v1/alerts?status=active",token,"",200).getAsJsonArray("items");assertEquals(1,alerts.size());
            api.setAnalysis(null);assertEquals(report.get("snapshot_sha256"),call(api,"GET","/v1/reports/"+report.get("report_id").getAsString(),token,"",200).get("snapshot_sha256"));
        }finally{engine.close();}
    }
}
