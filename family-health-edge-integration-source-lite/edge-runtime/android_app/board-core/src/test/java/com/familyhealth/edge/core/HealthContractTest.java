package com.familyhealth.edge.core;
import com.google.gson.*;
import org.junit.*;
import java.nio.file.*;
import java.util.*;
import static org.junit.Assert.*;

public class HealthContractTest {
    private Path file;private Sql sql;private EdgeStore store;private Capture capture;private EdgeApi api;
    private long now=1800000000000L;private String admin,member,ordinary;
    @Before public void open() throws Exception {
        file=Files.createTempFile("health-contract-", ".db");sql=new EdgeStoreTest.JdbcSql(file);
        store=new EdgeStore(sql,new AesPayloadCipher(new javax.crypto.spec.SecretKeySpec(new byte[32],"AES")),()->now);
        capture=new Capture(store);api=new EdgeApi(store,capture);admin=store.createSession("admin",List.of());
        member=store.createMember("家人").get("member_id").getAsString();ordinary=store.createSession("viewer",List.of(member));store.device("watch","表");store.bind("watch",member);
    }
    @After public void close() throws Exception {sql.close();Files.deleteIfExists(file);}
    private EdgeApi.Reply call(String method,String path,String token,String body){return api.dispatch(method,path,Map.of("authorization","Bearer "+token),body);}
    private JsonObject data(EdgeApi.Reply reply,int status){assertEquals(reply.body.toString(),status,reply.status);return reply.body.getAsJsonObject("data");}
    @Test public void sdkExtensionFieldsAndSleepIntervalSurviveConfirmationAndEncryptedReopen() {
        List<WatchSample> samples=WatchSample.fromSdk("sleep","watch",Map.of("startTime",now-7200000,"endTime",now,"deepSleepTotal",1200,"lightSleepTotal",6000,"sleepSegments",List.of(Map.of("vendorStage",7,"duration",600)),"vendorFirmwareExtra","kept"),now,true);
        assertEquals(2,samples.size());for(WatchSample sample:samples)capture.receive(sample);
        for(JsonObject pending:capture.pending())capture.confirm(pending.get("pending_id").getAsString(),member);
        EdgeStore reopened=new EdgeStore(sql,new AesPayloadCipher(new javax.crypto.spec.SecretKeySpec(new byte[32],"AES")),()->now);
        JsonObject record=reopened.measurements(member,10,null).get(0);
        assertTrue("the SDK record must not be reduced to just its mapped scalar",record.has("sdk_payload"));
        assertEquals("kept",record.getAsJsonObject("sdk_payload").get("vendorFirmwareExtra").getAsString());
        assertEquals(7,record.getAsJsonObject("sdk_payload").getAsJsonArray("sleepSegments").get(0).getAsJsonObject().get("vendorStage").getAsInt());
        assertEquals(EdgeStore.instant(now-7200000),record.get("period_start").getAsString());
    }
    @Test public void currentlyUnmappedVendorRecordRemainsQueryableWithoutInventingANumericReading() {
        List<WatchSample> samples=WatchSample.fromSdk("combined","watch",Map.of("startTime",now,"futureVendorIndex",Map.of("raw",17,"unknownUnit","vendor")),now,true);
        assertEquals("a new SDK field cannot disappear",1,samples.size());capture.receive(samples.get(0));
        JsonObject pending=capture.pending().get(0);capture.confirm(pending.get("pending_id").getAsString(),member);
        JsonObject saved=store.measurements(member,10,null).get(0);
        assertEquals("sdk_record",saved.get("metric").getAsString());assertTrue(saved.get("value").isJsonNull());
        assertEquals(17,saved.getAsJsonObject("sdk_payload").getAsJsonObject("futureVendorIndex").get("raw").getAsInt());
    }
    @Test public void sdkUpgradeDoesNotDuplicateLegacyReadingsAndRetainsPayloadsFromMultipleCallbackTypes() {
        store.save(new HeartSample("watch","device:"+now,now,72,"device"),true);
        for(WatchSample sample:WatchSample.fromSdk("heart","watch",Map.of("heartStartTime",now,"heartValue",72,"extraHeartField",9),now,true))capture.receive(sample);
        for(JsonObject pending:capture.pending())capture.confirm(pending.get("pending_id").getAsString(),member);
        assertEquals("upgrading the mapper must retain the original source identity",1,store.measurements(member,10,null,"heart_rate").size());
        for(WatchSample sample:WatchSample.fromSdk("combined","watch",Map.of("startTime",now,"heartValue",72,"extraCombinedField",17),now,true))capture.receive(sample);
        for(JsonObject pending:capture.pending())capture.confirm(pending.get("pending_id").getAsString(),member);
        List<JsonObject> rows=store.measurements(member,10,null,"heart_rate");assertEquals(1,rows.size());
        JsonObject payloads=rows.get(0).getAsJsonObject("sdk_payloads");assertNotNull(payloads);
        assertEquals(9,payloads.getAsJsonObject("heart").get("extraHeartField").getAsInt());assertEquals(17,payloads.getAsJsonObject("combined").get("extraCombinedField").getAsInt());
    }
    @Test public void pendingReadingsMergeSdkPayloadsBeforeOneConfirmation() {
        for(WatchSample sample:WatchSample.fromSdk("heart","watch",Map.of("heartStartTime",now,"heartValue",72,"heartExtra",9),now,true))capture.receive(sample);
        for(WatchSample sample:WatchSample.fromSdk("combined","watch",Map.of("startTime",now,"heartValue",72,"combinedExtra",17),now,true))capture.receive(sample);
        for(JsonObject pending:capture.pending())capture.confirm(pending.get("pending_id").getAsString(),member);
        List<JsonObject> rows=store.measurements(member,10,null,"heart_rate");assertEquals(1,rows.size());
        JsonObject payloads=rows.get(0).getAsJsonObject("sdk_payloads");assertNotNull(payloads);
        assertEquals(9,payloads.getAsJsonObject("heart").get("heartExtra").getAsInt());assertEquals(17,payloads.getAsJsonObject("combined").get("combinedExtra").getAsInt());
    }
    @Test public void historyFiltersDatesAndReturnsNoNextCursorWhenLastPageIsComplete() {
        store.save(new HeartSample("watch","old",now-86400000,65,"device"),true,member);store.save(new HeartSample("watch","today",now,72,"device"),true,member);
        String range="?from="+EdgeStore.instant(now-1000)+"&to="+EdgeStore.instant(now)+"&limit=1";
        JsonObject result=data(call("GET","/v1/members/"+member+"/measurements"+range,ordinary,""),200);
        assertEquals(1,result.getAsJsonArray("items").size());assertEquals(72,result.getAsJsonArray("items").get(0).getAsJsonObject().get("value").getAsInt());assertTrue(result.get("next_cursor").isJsonNull());
        assertEquals(400,call("GET","/v1/members/"+member+"/measurements?from=bad",ordinary,"").status);
    }
    @Test public void additionalSdkHistoryTypesAndRealtimeOxygenAreNotSilentlyDiscarded() {
        List<WatchSample> comprehensive=WatchSample.fromSdk("comprehensive","watch",Map.of("data",List.of(Map.of("time",now,"uricAcid",300,"vendorUnknown",List.of(1,2,3)))),now,true);
        assertEquals(1,comprehensive.size());assertTrue(comprehensive.get(0).recordOnly);
        assertEquals(300,comprehensive.get(0).sdkPayload.get("uricAcid").getAsInt());assertEquals(now,comprehensive.get(0).measuredAt);
        List<WatchSample> oxygen=WatchSample.fromSdk("blood_oxygen","watch",Map.of("bloodOxygenValue",98),now,false);
        assertEquals(1,oxygen.size());assertEquals("blood_oxygen",oxygen.get(0).metric);assertEquals(98,oxygen.get(0).value,0);assertEquals("received_at",oxygen.get(0).timeSource);
        List<WatchSample> sport=WatchSample.fromSdk("sport","watch",Map.of("sportStep",2000,"sportCalorie",70),now,false);
        assertEquals(2,sport.size());assertEquals("steps",sport.get(0).metric);
    }
    @Test public void invalidVendorTimestampKeepsRawRecordWithoutInventingAMeasurement() {
        List<WatchSample> rows=WatchSample.fromSdk("heart","watch",Map.of("heartStartTime",0L,"heartValue",72),now,true);
        assertEquals(1,rows.size());assertTrue(rows.get(0).recordOnly);assertEquals("received_at",rows.get(0).timeSource);
        capture.receive(rows.get(0));JsonObject saved=capture.confirm(capture.pending().get(0).get("pending_id").getAsString(),member);
        assertTrue(saved.get("value").isJsonNull());assertEquals(0,saved.getAsJsonObject("sdk_payload").get("heartStartTime").getAsLong());
    }
    private final class WatchPort implements EdgeApi.Control {
        final JsonObject command=new JsonObject();
        public JsonObject status(){JsonObject s=new JsonObject();s.addProperty("state","connected");s.addProperty("device_id","watch");return s;}
        public JsonObject submit(String type,String device){if(!type.equals("sync")||!device.equals("watch"))throw new AssertionError("wrong SDK request");command.addProperty("command_id","sdk-read-1");command.addProperty("status","running");return command.deepCopy();}
        public JsonObject command(String id){if(!id.equals("sdk-read-1"))throw new AssertionError("wrong SDK result");return command.deepCopy();}
        void receive(){capture.receive(new HeartSample("watch","sdk-new",now,73,"device"));command.addProperty("status","succeeded");}
    }
    @Test public void refreshingReadsTheWatchAndCoalescesConcurrentClientsBeforeHistoryIsAvailable() {
        WatchPort watch=new WatchPort();api.setControl(watch);store.authorizeCapture("watch",true);
        JsonObject first=data(call("POST","/v1/members/"+member+"/refresh",ordinary,"{}"),202);
        JsonObject other=data(call("POST","/v1/members/"+member+"/refresh",admin,"{}"),202);
        assertEquals(first.get("refresh_id"),other.get("refresh_id"));assertTrue(store.measurements(member,10,null).isEmpty());
        watch.receive();JsonObject complete=data(call("GET","/v1/refreshes/"+first.get("refresh_id").getAsString(),ordinary,""),200);
        assertEquals("succeeded",complete.get("status").getAsString());assertEquals(1,complete.get("saved_count").getAsInt());
        assertEquals(73,store.measurements(member,10,null).get(0).get("value").getAsInt());
    }
    @Test public void bindingCanAuthorizeNewRecordsAndImportFirstOwnersPendingHistory(){
        capture.receive(new HeartSample("watch","old-before-binding",now-1000,68,"device"));
        data(call("POST","/v1/devices/watch/binding",admin,"{\"member_id\":\""+member+"\",\"capture_authorized\":true,\"import_history\":true}"),200);
        assertTrue(capture.pending().isEmpty());
        capture.receive(new HeartSample("watch","new-after-binding",now,72,"device"));
        assertEquals(2,store.measurements(member,10,null).size());
        String other=store.createMember("另一位").get("member_id").getAsString();
        assertEquals(409,call("POST","/v1/devices/watch/binding",admin,"{\"member_id\":\""+other+"\",\"capture_authorized\":true,\"import_history\":true}").status);
        assertEquals(2,store.measurements(member,10,null).size());
        now+=1000;
        data(call("POST","/v1/devices/watch/binding",admin,"{\"member_id\":\""+other+"\",\"capture_authorized\":true}"),200);
        capture.receive(new HeartSample("watch","second-owner-new",now,80,"device"));
        assertEquals(2,store.measurements(member,10,null).size());
        assertEquals(80,store.measurements(other,10,null).get(0).get("value").getAsInt());
    }
    @Test public void refreshExposesPartialSuccessWithAlreadySavedReadings(){
        WatchPort watch=new WatchPort();api.setControl(watch);store.authorizeCapture("watch",true);
        String id=data(call("POST","/v1/members/"+member+"/refresh",admin,"{}"),202).get("refresh_id").getAsString();
        watch.receive();
        watch.command.addProperty("status","failed");
        watch.command.addProperty("error_code","SDK_SYNC_PARTIAL_FAILURE");
        watch.command.add("failed_history_types",JsonParser.parseString("[\"temperature:SDK_REJECTED\"]"));
        JsonObject result=data(call("GET","/v1/refreshes/"+id,admin,""),200);
        assertEquals("partial_success",result.get("status").getAsString());
        assertEquals(1,result.get("saved_count").getAsInt());
    }
    @Test public void successfulSdkReadDoesNotHidePendingConfirmationOrClaimDisconnectedWatchIsFresh() {
        WatchPort watch=new WatchPort();api.setControl(watch);
        JsonObject job=data(call("POST","/v1/members/"+member+"/refresh",ordinary,"{}"),202);watch.receive();
        JsonObject done=data(call("GET","/v1/refreshes/"+job.get("refresh_id").getAsString(),ordinary,""),200);
        assertEquals("requires_confirmation",done.get("status").getAsString());assertEquals(0,done.get("saved_count").getAsInt());assertEquals(1,done.get("pending_count").getAsInt());assertTrue(store.measurements(member,10,null).isEmpty());
        api.setControl(new EdgeApi.Control(){public JsonObject status(){return new JsonObject();}public JsonObject submit(String t,String d){throw new ApiError(409,"DEVICE_DISCONNECTED");}public JsonObject command(String id){throw new ApiError(404,"COMMAND_NOT_FOUND");}});
        EdgeApi.Reply failed=call("POST","/v1/members/"+member+"/refresh",ordinary,"{}");assertEquals(409,failed.status);assertEquals("DEVICE_DISCONNECTED",failed.body.getAsJsonObject("error").get("code").getAsString());
    }
    @Test public void refreshWaitingForConfirmationBecomesSuccessfulAfterRecordsAreConfirmed() {
        WatchPort watch=new WatchPort();api.setControl(watch);
        String id=data(call("POST","/v1/members/"+member+"/refresh",ordinary,"{}"),202).get("refresh_id").getAsString();watch.receive();
        assertEquals("requires_confirmation",data(call("GET","/v1/refreshes/"+id,ordinary,""),200).get("status").getAsString());
        capture.confirm(capture.pending().get(0).get("pending_id").getAsString(),member);
        JsonObject complete=data(call("GET","/v1/refreshes/"+id,ordinary,""),200);
        assertEquals("succeeded",complete.get("status").getAsString());assertEquals(1,complete.get("saved_count").getAsInt());assertEquals(0,complete.get("pending_count").getAsInt());
    }
    @Test public void expiredPendingRefreshNeverPretendsRecordsWereSaved() {
        WatchPort watch=new WatchPort();api.setControl(watch);
        String id=data(call("POST","/v1/members/"+member+"/refresh",ordinary,"{}"),202).get("refresh_id").getAsString();watch.receive();
        data(call("GET","/v1/refreshes/"+id,ordinary,""),200);now+=16*60000;
        JsonObject result=data(call("GET","/v1/refreshes/"+id,ordinary,""),200);
        assertEquals("failed",result.get("status").getAsString());assertEquals("CONFIRMATION_NOT_COMPLETED",result.get("error_code").getAsString());assertTrue(store.measurements(member,10,null).isEmpty());
    }
    @Test public void refreshPollingCannotDeadlockSdkCaptureWaitingForTheStore() throws Exception {
        WatchPort watch=new WatchPort();api.setControl(watch);
        String id=data(call("POST","/v1/members/"+member+"/refresh",ordinary,"{}"),202).get("refresh_id").getAsString();
        java.util.concurrent.CountDownLatch captured=new java.util.concurrent.CountDownLatch(1),continueCapture=new java.util.concurrent.CountDownLatch(1),completed=new java.util.concurrent.CountDownLatch(2);
        java.util.concurrent.atomic.AtomicReference<Throwable> failure=new java.util.concurrent.atomic.AtomicReference<>();
        Thread callback=new Thread(()->{try{synchronized(capture){captured.countDown();continueCapture.await();store.measurementCount(member);}}catch(Throwable e){failure.set(e);}finally{completed.countDown();}});callback.setDaemon(true);callback.start();assertTrue(captured.await(2,java.util.concurrent.TimeUnit.SECONDS));
        Thread poll=new Thread(()->{try{assertEquals(200,call("GET","/v1/refreshes/"+id,ordinary,"").status);}catch(Throwable e){failure.set(e);}finally{completed.countDown();}});poll.setDaemon(true);poll.start();
        for(int i=0;i<100&&poll.getState()!=Thread.State.BLOCKED;i++)Thread.sleep(5);
        continueCapture.countDown();assertTrue("SDK callback and HTTP progress must both finish",completed.await(3,java.util.concurrent.TimeUnit.SECONDS));
        if(failure.get()!=null)throw new AssertionError(failure.get());
    }
}
