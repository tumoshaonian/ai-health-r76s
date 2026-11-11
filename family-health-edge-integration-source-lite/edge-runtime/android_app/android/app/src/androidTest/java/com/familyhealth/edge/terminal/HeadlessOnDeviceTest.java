package com.familyhealth.edge.terminal;

import android.content.*;
import android.test.InstrumentationTestCase;
import com.familyhealth.edge.core.*;
import com.google.gson.*;
import java.io.File;
import java.util.*;

/** Android SQLite transaction + Keystore persistence, independent of physical Wi-Fi/BLE. */
@SuppressWarnings("deprecation")
public class HeadlessOnDeviceTest extends InstrumentationTestCase {
    private File file;private AndroidSql sql;private Context isolated;
    @Override protected void setUp() throws Exception {
        super.setUp();Context base=getInstrumentation().getTargetContext();file=new File(base.getCacheDir(),"headless-"+UUID.randomUUID()+".db");
        isolated=new ContextWrapper(base){@Override public File getDatabasePath(String ignored){return file;}};sql=new AndroidSql(isolated);
    }
    @Override protected void tearDown() throws Exception{sql.close();file.delete();new File(file+"-wal").delete();new File(file+"-shm").delete();super.tearDown();}
    private JsonObject call(EdgeApi api,String method,String path,String token,JsonObject body,String key,int expected){
        EdgeApi.Reply reply=api.dispatch(method,path,Map.of("authorization","Bearer "+token,"idempotency-key",key),body.toString());assertEquals(reply.body.toString(),expected,reply.status);return reply.body.getAsJsonObject("data");
    }
    public void testFactoryClaimRestartRefreshAndLogoutUseEncryptedPersistentCredentials(){
        EdgeStore store=new EdgeStore(sql,new BoardKeys().cipher(),System::currentTimeMillis);EdgeApi api=new EdgeApi(store,new Capture(store));
        JsonObject material=api.setup().factoryMaterial(),body=new JsonObject();body.add("code",material.get("code"));
        JsonObject first=call(api,"POST","/v1/setup/claim","",body,"android-first-claim-request-1234",201);
        String token=first.get("token").getAsString();sql.close();sql=new AndroidSql(isolated);
        store=new EdgeStore(sql,new BoardKeys().cipher(),System::currentTimeMillis);api=new EdgeApi(store,new Capture(store));
        assertEquals(first,call(api,"POST","/v1/setup/claim","",body,"android-first-claim-request-1234",201));
        JsonObject refresh=new JsonObject();refresh.add("refresh_token",first.get("refresh_token"));
        JsonObject second=call(api,"POST","/v1/sessions/refresh","",refresh,"android-refresh-request-123456",200);
        call(api,"DELETE","/v1/sessions/current",token,new JsonObject(),"",200);
        call(api,"GET","/v1/me",second.get("token").getAsString(),new JsonObject(),"",401);
        for(Map<String,Object> row:sql.query("SELECT payload FROM documents"))assertFalse(((String)row.get("payload")).contains(material.get("code").getAsString()));
    }
}
