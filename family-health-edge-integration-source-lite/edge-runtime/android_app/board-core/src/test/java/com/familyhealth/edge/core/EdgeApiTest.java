package com.familyhealth.edge.core;

import com.google.gson.*;
import org.junit.*;
import java.nio.file.*;
import java.util.*;
import static org.junit.Assert.*;

public class EdgeApiTest {
    private Path file;
    private Sql sql;
    private EdgeStore store;
    private Capture capture;
    private EdgeApi api;
    private long now=1800000000000L;
    @Before public void open() throws Exception {
        file=Files.createTempFile("edge-api-", ".db"); sql=new EdgeStoreTest.JdbcSql(file);
        store=new EdgeStore(sql,new PayloadCipher(){public String encrypt(String s){return s;}public String decrypt(String s){return s;}},()->now);
        capture=new Capture(store); api=new EdgeApi(store,capture);
    }
    @After public void close() throws Exception { sql.close(); Files.deleteIfExists(file); }
    private EdgeApi.Reply request(String method,String path,String token,String body) {
        return api.dispatch(method,path,token==null?Map.of():Map.of("authorization","Bearer "+token),body);
    }
    @Test public void healthIsPublicButMemberReadRequiresAuthorization() {
        assertEquals(200,request("GET","/v1/health",null,"").status);
        assertEquals(401,request("GET","/v1/members",null,"").status);
        String token=store.createSession("admin",List.of());
        assertEquals(201,request("POST","/v1/members",token,"{\"name\":\"甲\"}").status);
        store.revoke(token);
        assertEquals(401,request("GET","/v1/members",token,"").status);
    }
    @Test public void familyMemberCanReadEveryoneButCannotWriteProfiles() {
        String a=store.createMember("甲").get("member_id").getAsString();
        String b=store.createMember("乙").get("member_id").getAsString();
        new FamilyService(store).setMemberRole(a,"member");
        String token=store.createSession("viewer",List.of(a));
        assertEquals(200,request("GET","/v1/members/"+a+"/measurements",token,"").status);
        assertEquals(200,request("GET","/v1/members/"+b+"/measurements",token,"").status);
        assertEquals(403,request("POST","/v1/members",token,"{\"name\":\"丙\"}").status);
    }
    @Test public void localPairingCodeIsSingleUseAndExpires() {
        JsonObject pairing=api.newPairing();
        assertTrue("pairing must provide a local code",pairing.has("code"));
        String body="{\"code\":\""+pairing.get("code").getAsString()+"\"}";
        EdgeApi.Reply claim=request("POST","/v1/pairings/claim",null,body);
        assertEquals(201,claim.status);
        assertEquals(401,request("POST","/v1/pairings/claim",null,body).status);
        pairing=api.newPairing(); now+=121000;
        assertEquals(401,request("POST","/v1/pairings/claim",null,"{\"code\":\""+pairing.get("code").getAsString()+"\"}").status);
    }
    @Test public void captureWaitsForConfirmationAndExplicitGrantOnlyCoversLaterSamples() {
        String member=store.createMember("甲").get("member_id").getAsString();
        store.device("watch-a","手表"); store.bind("watch-a",member);
        HeartSample sample=new HeartSample("watch-a","first",now,72,"device");
        capture.receive(sample);
        assertEquals(0,store.measurements(member,200,null).size());
        assertEquals(1,capture.pending().size());
        capture.confirm(capture.pending().get(0).get("pending_id").getAsString());
        assertEquals(1,store.measurements(member,200,null).size());
        capture.receive(sample);
        assertEquals("confirmed replay must not require confirmation again",0,capture.pending().size());
        store.authorizeCapture("watch-a",true); now+=1000;
        capture.receive(new HeartSample("watch-a","second",now,73,"device"));
        assertEquals(2,store.measurements(member,200,null).size());
        store.authorizeCapture("watch-a",false); now+=1000;
        capture.receive(new HeartSample("watch-a","third",now,74,"device"));
        assertEquals(2,store.measurements(member,200,null).size());
        assertEquals(1,capture.pending().size());
    }
    @Test public void malformedBodyAndUnboundedHistoryFailWithoutInventingData() {
        String member=store.createMember("甲").get("member_id").getAsString();
        String token=store.createSession("admin",List.of());
        assertEquals(400,request("POST","/v1/members",token,"[]").status);
        assertEquals(400,request("GET","/v1/members/"+member+"/measurements?limit=201",token,"").status);
        EdgeApi.Reply reply=request("GET","/v1/members/"+member+"/measurements",token,"");
        assertEquals(200,reply.status);
        assertTrue(reply.body.getAsJsonObject("data").getAsJsonArray("items").isEmpty());
    }
    @Test public void familyEventStreamIncludesOtherMembersAndPairingLocksAfterFiveFailures() {
        String a=store.createMember("甲").get("member_id").getAsString(),b=store.createMember("乙").get("member_id").getAsString();
        store.device("watch-a","手表");store.bind("watch-a",b);store.save(new HeartSample("watch-a","b1",now,72,"device"),true);
        String viewer=store.createSession("viewer",List.of(a));
        EdgeApi.Reply events=request("GET","/v1/events",viewer,"");
        assertEquals(200,events.status);assertEquals(1,events.body.getAsJsonObject("data").getAsJsonArray("items").size());
        JsonObject pairing=api.newPairing();
        for(int i=0;i<5;i++)assertEquals(401,request("POST","/v1/pairings/claim",null,"{\"code\":\"invalid\"}").status);
        assertEquals(401,request("POST","/v1/pairings/claim",null,"{\"code\":\""+pairing.get("code").getAsString()+"\"}").status);
    }
    @Test public void archivingRetainsMeasurementsAndRevokesDeviceCaptureGrant() {
        String member=store.createMember("甲").get("member_id").getAsString();
        store.device("watch-a","手表");store.bind("watch-a",member);store.authorizeCapture("watch-a",true);
        store.save(new HeartSample("watch-a","one",now,72,"device"),true);
        String token=store.createSession("admin",List.of());
        assertEquals(200,request("DELETE","/v1/members/"+member,token,"").status);
        assertEquals(404,request("GET","/v1/members/"+member+"/measurements",token,"").status);
        assertFalse(store.devices().get(0).get("capture_authorized").getAsBoolean());
        assertEquals(1,((Number)sql.query("SELECT COUNT(*) AS n FROM measurements WHERE member_id=?",member).get(0).get("n")).intValue());
        assertEquals(2,store.events(0,100).size());
    }
    @Test public void storageFailureIsReportedAsServiceFailureRatherThanInvalidUserInput() {
        String token=store.createSession("admin",List.of());
        sql.close();
        assertEquals(503,request("GET","/v1/members",token,"").status);
    }
    @Test public void historyBeforeBindingRequiresExplicitMemberConfirmation() {
        String member=store.createMember("甲").get("member_id").getAsString();
        store.device("watch-a","手表");store.bind("watch-a",member);
        capture.receive(new HeartSample("watch-a","historical",now-3600000,72,"device"));
        String pending=capture.pending().get(0).get("pending_id").getAsString();
        try { capture.confirm(pending); fail("unknown ownership must not be guessed"); } catch(ApiError expected) { assertEquals("NO_BINDING_AT_MEASUREMENT_TIME",expected.code); }
        JsonObject saved=capture.confirm(pending,member);
        assertEquals(member,saved.get("member_id").getAsString());
        assertEquals("user_confirmed_assignment",saved.get("ownership_source").getAsString());
    }
}
