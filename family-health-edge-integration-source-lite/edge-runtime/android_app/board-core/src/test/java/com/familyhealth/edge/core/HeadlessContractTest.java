package com.familyhealth.edge.core;

import com.google.gson.*;
import org.junit.*;
import java.nio.file.*;
import java.util.*;
import static org.junit.Assert.*;

/** Real routing, encrypted SQLite, expiry and response-loss retries. */
public class HeadlessContractTest {
    private Path file; private Sql sql; private EdgeStore store; private EdgeApi api;
    private long now=1800000000000L;
    private static final String CODE="factory-code-unique-123456", KEY="client-random-request-key-12345678";
    @Before public void open() throws Exception {
        file=Files.createTempFile("headless-", ".db");sql=new EdgeStoreTest.JdbcSql(file);
        store=new EdgeStore(sql,new AesPayloadCipher(new javax.crypto.spec.SecretKeySpec(new byte[32],"AES")),()->now);
        JsonObject factory=new JsonObject();factory.addProperty("code_hash",EdgeStore.sha256(CODE));
        store.putDocument("setup","factory",null,factory);api=new EdgeApi(store,new Capture(store));
    }
    @After public void close() throws Exception {sql.close();Files.deleteIfExists(file);}
    private EdgeApi.Reply call(String method,String path,String token,String body,String key){
        return api.dispatch(method,path,Map.of("authorization","Bearer "+token,"idempotency-key",key),body);
    }
    private JsonObject data(EdgeApi.Reply r,int expected){assertEquals(r.body.toString(),expected,r.status);return r.body.getAsJsonObject("data");}
    private JsonObject claim(){return data(call("POST","/v1/setup/claim","","{\"code\":\""+CODE+"\"}",KEY),201);}
    @Test public void publicStatusDoesNotRequireTokenOrExposeSecrets(){
        JsonObject status=data(call("GET","/v1/setup/status","","",""),200);
        assertFalse(status.get("claimed").getAsBoolean());assertEquals(store.terminalId(),status.get("terminal_id").getAsString());
        assertFalse(status.toString().contains(CODE));assertFalse(status.has("token"));assertFalse(status.has("ssid"));
    }
    @Test public void firstClaimIsOnceButSameRetrySurvivesApiRestart(){
        JsonObject first=claim();assertTrue(first.has("refresh_token"));assertEquals("admin",first.getAsJsonObject("identity").get("role").getAsString());
        api=new EdgeApi(store,new Capture(store));assertEquals(first,claim());
        JsonObject joined=data(call("POST","/v1/setup/claim","","{\"code\":\""+CODE+"\"}",KEY+"other"),201);
        assertEquals("admin",joined.getAsJsonObject("identity").get("role").getAsString());
        assertEquals(400,call("POST","/v1/setup/claim","","{\"code\":\""+CODE+"\"}","").status);
        assertEquals(401,call("POST","/v1/setup/claim","","{\"code\":\"wrong\"}",KEY).status);
        now+=120001;
        assertEquals("admin",claim().getAsJsonObject("identity").get("role").getAsString());
    }
    @Test public void permanentCodeImmediatelyPairsAnotherClientAsSeparateAdministrator(){
        String admin=claim().get("token").getAsString();
        now+=180000;
        String body="{\"code\":\""+CODE+"\",\"client_name\":\"新手机\"}";
        String key=KEY+"next";
        JsonObject joined=data(call("POST","/v1/setup/claim","",body,key),201);
        JsonObject identity=joined.getAsJsonObject("identity");
        JsonObject owner=data(call("GET","/v1/me",admin,"",""),200);
        assertEquals("admin",identity.get("role").getAsString());
        assertNotEquals(owner.get("account_id"),identity.get("account_id"));
        api=new EdgeApi(store,new Capture(store));
        assertEquals(joined,data(call("POST","/v1/setup/claim","",body,key),201));
        assertEquals(201,call("POST","/v1/setup/claim","",body,KEY+"new-device").status);
    }
    @Test public void accessExpiresButRefreshRestoresWithoutPairingAndLogoutRevokesWholeChain(){
        JsonObject first=claim();String old=first.get("token").getAsString(),refresh=first.get("refresh_token").getAsString();
        now+=31L*86400000;
        assertEquals(401,call("GET","/v1/me",old,"","").status);
        String body="{\"refresh_token\":\""+refresh+"\"}";
        JsonObject next=data(call("POST","/v1/sessions/refresh","",body,KEY+"refresh"),200);
        assertEquals(next,data(call("POST","/v1/sessions/refresh","",body,KEY+"refresh"),200));
        assertEquals(401,call("POST","/v1/sessions/refresh","",body,KEY+"replay").status);
        String token=next.get("token").getAsString();assertEquals(200,call("GET","/v1/me",token,"","").status);
        data(call("DELETE","/v1/sessions/current",token,"",""),200);
        assertEquals(401,call("GET","/v1/me",token,"","").status);
        assertEquals(401,call("POST","/v1/sessions/refresh","","{\"refresh_token\":\""+next.get("refresh_token").getAsString()+"\"}",KEY).status);
        assertEquals(401,call("POST","/v1/sessions/refresh","",body,KEY+"refresh").status);
    }
    @Test public void wifiEndpointsEnforceAdminAndDoNotPretendUnavailableHardwareSucceeded(){
        String admin=claim().get("token").getAsString(),viewer=store.createSession("member",List.of());
        for(String path:List.of("/v1/setup/wifi/scans","/v1/setup/wifi/connections")){
            assertEquals(401,call("POST",path,"","{}","").status);
            assertEquals(403,call("POST",path,viewer,"{}","").status);
            assertEquals(503,call("POST",path,admin,"{}","").status);
        }
    }
    @Test public void factoryProvisioningBeforeClaimCanOnlyManageItsOwnWifiTasks(){
        Network network=new Network();
        try(WifiSetup wifi=new WifiSetup(store,network)){
            api.setWifi(wifi);
            JsonObject factory=api.setup().factoryMaterial();
            JsonObject proof=new JsonObject();
            proof.add("setup_key",factory.get("setup_key"));
            String path="/v1/setup/provisioning-sessions";
            assertEquals(401,call("POST",path,"","{\"setup_key\":\"invalid\"}","").status);
            String token=data(call("POST",path,"",proof.toString(),""),201).get("token").getAsString();
            String other=data(call("POST",path,"",proof.toString(),""),201).get("token").getAsString();
            assertEquals(401,call("GET","/v1/me",token,"","").status);
            String body="{\"client_request_id\":\"unique-network-request-001\",\"ssid\":\"home\",\"security\":\"open\"}";
            String connections="/v1/setup/wifi/connections";
            EdgeApi.Reply reply=call("POST",connections,token,body,"");
            String id=data(reply,202).get("connection_id").getAsString();
            assertEquals(404,call("GET",connections+"/"+id,other,"","").status);
            assertEquals(0,network.connections);
            reply.afterSent.run();
            assertEquals(1,network.connections);
            assertEquals(200,call("GET",connections+"/"+id,token,"","").status);
            claim();
            assertEquals(401,call("GET",connections+"/"+id,token,"","").status);
            assertEquals(409,call("POST",path,"",proof.toString(),"").status);
        }
    }
    @Test public void printedCodeCannotRecoverClaimedBoxWithoutLocalWindow(){
        claim();assertEquals(409,call("POST","/v1/setup/recovery/claim","","{\"code\":\""+CODE+"\"}",KEY+"recover").status);
    }
    @Test public void oldPairingStillWorksAndNowReturnsRenewableCredentials(){
        String code=api.newPairing().get("code").getAsString();
        JsonObject result=data(call("POST","/v1/pairings/claim","","{\"code\":\""+code+"\"}",""),201);
        assertTrue(result.has("expires_at"));assertTrue(result.has("refresh_token"));assertTrue(result.has("refresh_expires_at"));
    }
    @Test public void recoveryRetainsHealthRecordsAndRevokesPriorCredentials(){
        JsonObject first=claim();String member=store.createMember("保留的成员").get("member_id").getAsString();
        api.setup().openRecoveryWindow();JsonObject result=data(call("POST","/v1/setup/recovery/claim","","{\"code\":\""+CODE+"\"}",KEY+"recover"),201);
        assertEquals(401,call("GET","/v1/me",first.get("token").getAsString(),"","").status);
        assertEquals(member,store.members().get(0).get("member_id").getAsString());
        assertEquals(200,call("GET","/v1/me",result.get("token").getAsString(),"","").status);
        assertEquals(409,call("POST","/v1/setup/recovery/claim","","{\"code\":\""+CODE+"\"}",KEY+"another").status);
    }
    @Test public void refreshReplayReportsCurrentRoleRatherThanTheOldAdminSnapshot(){
        JsonObject first=claim();String admin=first.get("token").getAsString();
        String member=store.createMember("另一管理员").get("member_id").getAsString();new FamilyService(store).setMemberRole(member,"admin");
        String body="{\"refresh_token\":\""+first.get("refresh_token").getAsString()+"\"}";
        data(call("POST","/v1/sessions/refresh","",body,KEY),200);
        String account=data(call("GET","/v1/me",admin,"",""),200).get("account_id").getAsString();new FamilyService(store).setAccountRole(account,"member");
        JsonObject retry=data(call("POST","/v1/sessions/refresh","",body,KEY),200);
        assertEquals("member",retry.getAsJsonObject("identity").get("role").getAsString());
    }
    @Test public void connectionWaitsForHttpFlushAndDoesNotLeakPasswordOrRepeatNetworkChange(){
        String token=claim().get("token").getAsString();Network network=new Network();
        try(WifiSetup wifi=new WifiSetup(store,network)){
            api.setWifi(wifi);String body="{\"client_request_id\":\"unique-network-request-001\",\"ssid\":\"家庭网络\",\"security\":\"wpa2_psk\",\"password\":\"private-password\"}";
            EdgeApi.Reply reply=call("POST","/v1/setup/wifi/connections",token,body,"");JsonObject task=data(reply,202);String id=task.get("connection_id").getAsString();
            assertEquals(0,network.connections);assertFalse(reply.body.toString().contains("private-password"));
            reply.afterSent.run();assertEquals(1,network.connections);
            EdgeApi.Reply retry=call("POST","/v1/setup/wifi/connections",token,body,"");assertEquals(id,data(retry,202).get("connection_id").getAsString());retry.afterSent.run();assertEquals(1,network.connections);
            assertEquals(409,call("POST","/v1/setup/wifi/connections",token,body.replace("家庭网络","另一网络"),"").status);
            JsonObject done=new JsonObject();done.addProperty("address","192.168.1.20");network.connected.accept(done);
            assertEquals("succeeded",data(call("GET","/v1/setup/wifi/connections/"+id,token,"",""),200).get("status").getAsString());
        }
    }
    @Test public void lostAcknowledgementDoesNotLockOutFutureNetworkConfiguration(){
        String token=claim().get("token").getAsString();Network network=new Network();
        try(WifiSetup wifi=new WifiSetup(store,network)){
            api.setWifi(wifi);String body="{\"client_request_id\":\"unique-network-request-001\",\"ssid\":\"home\",\"security\":\"open\"}";
            data(call("POST","/v1/setup/wifi/connections",token,body,""),202);
            now+=70000;
            data(call("POST","/v1/setup/wifi/connections",token,body.replace("001","002"),""),202);
            assertEquals(0,network.connections);
        }
    }
    @Test public void networkFailureRestoresConnectivityAndSurvivesReopen(){
        String token=claim().get("token").getAsString();Network network=new Network();String id;
        try(WifiSetup wifi=new WifiSetup(store,network)){
            api.setWifi(wifi);EdgeApi.Reply reply=call("POST","/v1/setup/wifi/connections",token,"{\"client_request_id\":\"unique-network-request-001\",\"ssid\":\"home\",\"security\":\"open\"}","");
            id=data(reply,202).get("connection_id").getAsString();reply.afterSent.run();network.failed.accept("WIFI_AUTHENTICATION_FAILED");assertEquals(1,network.restores);
        }
        try(WifiSetup reopened=new WifiSetup(store,network)){api.setWifi(reopened);JsonObject task=data(call("GET","/v1/setup/wifi/connections/"+id,token,"",""),200);assertEquals("failed",task.get("status").getAsString());assertEquals("WIFI_AUTHENTICATION_FAILED",task.get("error_code").getAsString());}
    }
    private static final class Network implements WifiSetup.Backend{
        int connections,restores;java.util.function.Consumer<JsonObject> connected;java.util.function.Consumer<String> failed;
        public JsonObject status(){return JsonParser.parseString("{\"setup_state\":\"ap_ready\",\"capabilities\":{\"wifi_scan\":true,\"wifi_configure\":true,\"ap_sta_concurrent\":null}}").getAsJsonObject();}
        public void scan(java.util.function.Consumer<JsonArray> success,java.util.function.Consumer<String> failure){success.accept(new JsonArray());}
        public void connect(JsonObject request,java.util.function.Consumer<JsonObject> success,java.util.function.Consumer<String> failure){connections++;connected=success;failed=failure;}
        public void restore(){restores++;}
    }
    @Test public void disconnectWithTwoTargetsRequiresExplicitDeviceAndDoesNotStopTheOther(){
        String token=claim().get("token").getAsString();store.device("watchA","甲");store.device("watchB","乙");
        EdgeApi.Control backend=new EdgeApi.Control(){
            public JsonObject status(){return JsonParser.parseString("{\"state\":\"ready\",\"simultaneous_connections\":2,\"connections\":[]}").getAsJsonObject();}
            public JsonObject submit(String type,String device){JsonObject result=new JsonObject();result.addProperty("command_id",type+device);result.addProperty("status","accepted");return result;}
            public JsonObject command(String id){return new JsonObject();}
        };api.setControl(backend);
        for(String d:List.of("watchA","watchB"))data(call("POST","/v1/device-commands",token,"{\"type\":\"connect\",\"device_id\":\""+d+"\"}",""),202);
        assertEquals(409,call("POST","/v1/device-commands",token,"{\"type\":\"disconnect\"}","").status);
        data(call("POST","/v1/device-commands",token,"{\"type\":\"disconnect\",\"device_id\":\"watchA\"}",""),202);
        JsonArray connections=data(call("GET","/v1/devices/status",token,"",""),200).getAsJsonObject("collector").getAsJsonArray("connections");
        JsonObject b=null;for(JsonElement raw:connections)if(raw.getAsJsonObject().get("device_id").getAsString().equals("watchB"))b=raw.getAsJsonObject();
        assertNotNull(b);assertTrue(b.get("auto_connect").getAsBoolean());
    }
    @Test public void refreshCountDoesNotIncludeAnotherWatchBoundToSameMember(){
        String token=claim().get("token").getAsString(),member=store.createMember("甲").get("member_id").getAsString();
        for(String d:List.of("watchA","watchB")){store.device(d,d);store.bind(d,member);}
        api.setControl(new EdgeApi.Control(){
            public JsonObject status(){return new JsonObject();}
            public JsonObject submit(String type,String device){return JsonParser.parseString("{\"command_id\":\"syncA\",\"status\":\"accepted\"}").getAsJsonObject();}
            public JsonObject command(String id){return JsonParser.parseString("{\"status\":\"running\"}").getAsJsonObject();}
        });
        String id=data(call("POST","/v1/members/"+member+"/refresh",token,"{\"device_id\":\"watchA\"}",""),202).get("refresh_id").getAsString();
        store.save(new HeartSample("watchB","other-watch",now,75,"device"),true);
        assertEquals(0,data(call("GET","/v1/refreshes/"+id,token,"",""),200).get("saved_count").getAsInt());
    }
    @Test public void rejectedLastAdminArchiveMustNotDisconnectTheirWatch(){
        String owner=claim().get("token").getAsString(),member=store.createMember("管理员").get("member_id").getAsString();FamilyService family=new FamilyService(store);
        family.setMemberRole(member,"admin");String admin=store.createSession("member",List.of(member));
        family.setAccountRole(store.session(owner).get("account_id").getAsString(),"member");store.device("watch","表");store.bind("watch",member);
        int[] stopped={0};api.setControl(new EdgeApi.Control(){
            public JsonObject status(){return new JsonObject();}
            public JsonObject submit(String type,String device){stopped[0]++;return new JsonObject();}
            public JsonObject command(String id){return new JsonObject();}
        });
        assertEquals(409,call("DELETE","/v1/members/"+member,admin,"","").status);assertEquals(0,stopped[0]);
    }
}
