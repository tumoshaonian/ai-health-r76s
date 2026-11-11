package com.familyhealth.edge.core;

import com.google.gson.*;
import org.junit.*;
import java.nio.file.*;
import java.util.*;
import static org.junit.Assert.*;

/** Contract 2: exercise real encrypted SQLite and routing, including existing sessions. */
public class FamilyContractTest {
    private Path file; private Sql sql; private EdgeStore store; private Capture capture; private EdgeApi api;
    private final long now=1800000000000L;
    private String admin;
    @Before public void open() throws Exception {
        file=Files.createTempFile("family-contract-", ".db");sql=new EdgeStoreTest.JdbcSql(file);
        store=new EdgeStore(sql,new AesPayloadCipher(new javax.crypto.spec.SecretKeySpec(new byte[32],"AES")),()->now);
        capture=new Capture(store);api=new EdgeApi(store,capture);admin=store.createSession("admin",List.of());
    }
    @After public void close() throws Exception {sql.close();Files.deleteIfExists(file);}
    private EdgeApi.Reply call(String method,String path,String token,String body){return api.dispatch(method,path,Map.of("authorization","Bearer "+token),body);}
    private JsonObject data(EdgeApi.Reply r,int status){assertEquals(r.body.toString(),status,r.status);return r.body.getAsJsonObject("data");}
    private String member(String name){return store.createMember(name).get("member_id").getAsString();}
    @Test public void newProfilesAreAdministratorsByDefault() {
        JsonObject profile=data(call("POST","/v1/members",admin,"{\"name\":\"新成员\"}"),201);
        assertEquals("admin",profile.get("role").getAsString());
    }
    @Test public void upgradePromotesExistingProfilesAndLoginAccountsOnlyOnce() {
        String id=member("旧成员");
        FamilyService family=new FamilyService(store);
        family.setMemberRole(id,"member");
        String linked=store.createSession("member",List.of(id)),unlinked=store.createInvitedSession("member");
        String unlinkedId=store.session(unlinked).get("account_id").getAsString();
        sql.execute("DELETE FROM board_meta WHERE key='family_admin_defaults_migrated'");
        PayloadCipher cipher=new AesPayloadCipher(new javax.crypto.spec.SecretKeySpec(new byte[32],"AES"));
        EdgeStore upgraded=new EdgeStore(sql,cipher,()->now);
        assertEquals("admin",upgraded.member(id).get("role").getAsString());
        assertEquals("admin",upgraded.session(linked).get("role").getAsString());
        assertEquals("admin",upgraded.session(unlinked).get("role").getAsString());
        new FamilyService(upgraded).setMemberRole(id,"member");
        new FamilyService(upgraded).setAccountRole(unlinkedId,"member");
        EdgeStore reopened=new EdgeStore(sql,cipher,()->now);
        assertEquals("member",reopened.session(linked).get("role").getAsString());
        assertEquals("member",reopened.session(unlinked).get("role").getAsString());
    }
    @Test public void completeProfilePatchPreservesOmittedFieldsAndRejectsBadInput() {
        String id=data(call("POST","/v1/members",admin,"{\"name\":\"家人\",\"relation\":\"父亲\",\"gender\":\"男\",\"age\":68,\"medical_history\":\"自述病史\",\"height_cm\":170}"),201).get("member_id").getAsString();
        JsonObject profile=data(call("PATCH","/v1/members/"+id,admin,"{\"age\":69}"),200);
        assertEquals("父亲",profile.get("relation").getAsString());assertEquals(69,profile.get("age").getAsInt());
        assertEquals("自述病史",profile.get("medical_history").getAsString());assertEquals(id,profile.get("id").getAsString());
        assertEquals(400,call("PATCH","/v1/members/"+id,admin,"{\"age\":-1}").status);
        assertEquals(400,call("PATCH","/v1/members/"+id,admin,"{\"role\":\"admin\"}").status);
        assertEquals("家人",data(call("GET","/v1/members/"+id,admin,""),200).get("name").getAsString());
    }
    @Test public void ordinaryFamilyAccountReadsEveryoneButCannotEditProfilesOrPermissions() {
        String a=member("甲"),b=member("乙");
        new FamilyService(store).setMemberRole(a,"member");
        String viewer=store.createSession("viewer",List.of(a));
        assertEquals(2,data(call("GET","/v1/members",viewer,""),200).getAsJsonArray("items").size());
        assertEquals(200,call("GET","/v1/members/"+b,viewer,"").status);
        assertEquals(403,call("PATCH","/v1/members/"+b,viewer,"{\"name\":\"冒改\"}").status);
        assertEquals(403,call("PATCH","/v1/members/"+a+"/role",viewer,"{\"role\":\"admin\"}").status);
        assertEquals(403,call("POST","/v1/pairings",viewer,"{}").status);
    }
    @Test public void roleChangesApplyToExistingTokensAndLastAdministratorIsProtected() {
        String id=member("另一管理员");
        data(call("PATCH","/v1/members/"+id+"/role",admin,"{\"role\":\"admin\"}"),200);
        String token=store.createSession("viewer",List.of(id));
        assertEquals("admin",data(call("GET","/v1/me",token,""),200).get("role").getAsString());
        data(call("PATCH","/v1/members/"+id+"/role",admin,"{\"role\":\"member\"}"),200);
        assertEquals("member",data(call("GET","/v1/me",token,""),200).get("role").getAsString());
        assertEquals(403,call("POST","/v1/members",token,"{\"name\":\"越权\"}").status);
        String owner=data(call("GET","/v1/me",admin,""),200).get("account_id").getAsString();
        assertEquals(409,call("PATCH","/v1/accounts/"+owner+"/role",admin,"{\"role\":\"member\"}").status);
    }
    @Test public void ordinaryPairingCannotChooseAdminAndHistoryEntriesAreMemberScoped() {
        String code=api.newPairing().get("code").getAsString();
        String token=data(call("POST","/v1/pairings/claim","unused","{\"code\":\""+code+"\"}"),201).get("token").getAsString();
        assertEquals("member",data(call("GET","/v1/me",token,""),200).get("role").getAsString());
        assertEquals(401,call("POST","/v1/pairings/claim","unused","{\"code\":\""+code+"\"}").status);
        String a=member("甲"),b=member("乙");
        String entry=data(call("POST","/v1/members/"+a+"/medical-history",admin,"{\"name\":\"自述病史\",\"category\":\"chronic\",\"diagnosed_at\":\"2020-01-01\",\"note\":\"用户录入\"}"),201).get("id").getAsString();
        assertEquals(1,data(call("GET","/v1/members/"+a+"/medical-history",token,""),200).getAsJsonArray("items").size());
        assertEquals(404,call("PATCH","/v1/members/"+b+"/medical-history/"+entry,admin,"{\"note\":\"错人\"}").status);
        assertEquals(403,call("DELETE","/v1/members/"+a+"/medical-history/"+entry,token,"").status);
    }
    @Test public void removingMemberArchivesMeasurementsAndStopsAccountAndCollection() {
        String id=member("甲");store.device("watch","表");store.bind("watch",id);
        store.save(new HeartSample("watch","saved",now,72,"device"),true);
        String memberToken=store.createSession("viewer",List.of(id));
        data(call("DELETE","/v1/members/"+id,admin,""),200);
        assertEquals(0,store.members().size());
        assertEquals(1,((Number)sql.query("SELECT COUNT(*) AS n FROM measurements WHERE member_id=?",id).get(0).get("n")).intValue());
        assertEquals(401,call("GET","/v1/members",memberToken,"").status);
        assertTrue(store.devices().get(0).get("member_id").isJsonNull());
        assertFalse(store.devices().get(0).get("capture_authorized").getAsBoolean());
    }
    @Test public void reopenedStoreKeepsFamilyIdentityProfilesAndSessions() {
        String id=member("持久成员");
        data(call("PATCH","/v1/members/"+id,admin,"{\"relation\":\"母亲\",\"age\":62}"),200);
        String family=data(call("GET","/v1/family",admin,""),200).get("family_id").getAsString();
        EdgeStore reopened=new EdgeStore(sql,new AesPayloadCipher(new javax.crypto.spec.SecretKeySpec(new byte[32],"AES")),()->now);
        EdgeApi other=new EdgeApi(reopened,new Capture(reopened));
        EdgeApi.Reply r=other.dispatch("GET","/v1/family",Map.of("authorization","Bearer "+admin),"");
        assertEquals(family,data(r,200).get("family_id").getAsString());assertEquals("母亲",reopened.member(id).get("relation").getAsString());
        String encrypted=(String)sql.query("SELECT payload FROM members WHERE id=?",id).get(0).get("payload");
        assertFalse(encrypted.contains("母亲"));
    }
    @Test public void dormantLegacyAdminSessionCannotUndoADemotionAfterUpgrade() {
        String id=member("迁移成员");
        PayloadCipher cipher=new AesPayloadCipher(new javax.crypto.spec.SecretKeySpec(new byte[32],"AES"));
        sql.execute("INSERT INTO sessions(hash,payload,expires_at) VALUES(?,?,?)",EdgeStore.sha256("legacy-session-token-00000000000000"),cipher.encrypt("{\"role\":\"admin\",\"member_ids\":[\""+id+"\"]}"),now+86400000);
        EdgeStore migrated=new EdgeStore(sql,cipher,()->now);EdgeApi upgraded=new EdgeApi(migrated,new Capture(migrated));
        assertEquals(200,upgraded.dispatch("PATCH","/v1/members/"+id+"/role",Map.of("authorization","Bearer "+admin),"{\"role\":\"member\"}").status);
        JsonObject me=data(upgraded.dispatch("GET","/v1/me",Map.of("authorization","Bearer legacy-session-token-00000000000000"),""),200);
        assertEquals("member",me.get("role").getAsString());
    }
    @Test public void deviceNamingSurvivesSdkRediscoveryAndFamilyCanReadRealCollectorStatus() {
        store.device("watch","厂商表名");String viewer=store.createSession("viewer",List.of());
        assertEquals(403,call("PATCH","/v1/devices/watch",viewer,"{\"name\":\"越权\"}").status);
        data(call("PATCH","/v1/devices/watch",admin,"{\"name\":\"父亲的手表\"}"),200);store.device("watch","厂商新名称");
        assertEquals("父亲的手表",store.devices().get(0).get("name").getAsString());
        api.setControl(new EdgeApi.Control(){public JsonObject status(){return JsonParser.parseString("{\"state\":\"connected\",\"simulated\":false}").getAsJsonObject();}public JsonObject submit(String t,String d){throw new UnsupportedOperationException();}public JsonObject command(String id){throw new UnsupportedOperationException();}});
        JsonObject status=data(call("GET","/v1/devices/status",viewer,""),200);
        assertEquals("connected",status.getAsJsonObject("collector").get("state").getAsString());
        assertTrue(status.has("terminal"));
    }
    @Test public void profileHistorySummaryAndStructuredHistoryAreTheSameMemberData() {
        String id=member("病史同步成员");
        data(call("PATCH","/v1/members/"+id,admin,"{\"medical_history\":\"用户填写的旧病史\"}"),200);
        JsonArray entries=data(call("GET","/v1/members/"+id+"/medical-history",admin,""),200).getAsJsonArray("items");
        assertEquals(1,entries.size());String entry=entries.get(0).getAsJsonObject().get("id").getAsString();
        data(call("PATCH","/v1/members/"+id+"/medical-history/"+entry,admin,"{\"name\":\"修改后的病史\"}"),200);
        assertEquals("修改后的病史",data(call("GET","/v1/members/"+id,admin,""),200).get("medical_history").getAsString());
        data(call("DELETE","/v1/members/"+id+"/medical-history/"+entry,admin,""),200);
        assertTrue(data(call("GET","/v1/members/"+id,admin,""),200).get("medical_history").isJsonNull());
    }
    @Test public void accountRoleMutationReturnsIdentityAndChangesLinkedMembersExistingSession() {
        String id=member("账号角色测试"),token=store.createSession("viewer",List.of(id));
        String account=data(call("GET","/v1/me",token,""),200).get("account_id").getAsString();
        JsonObject changed=data(call("PATCH","/v1/accounts/"+account+"/role",admin,"{\"role\":\"admin\"}"),200);
        assertTrue("account route must return an account identity",changed.has("account_id"));
        assertEquals(account,changed.get("account_id").getAsString());assertEquals("admin",changed.get("role").getAsString());
        assertEquals("admin",data(call("GET","/v1/me",token,""),200).get("role").getAsString());
    }
    @Test public void pendingInvitationIsInvalidWhenItsIssuerLosesAdministratorRole() {
        String id=member("邀请签发者");data(call("PATCH","/v1/members/"+id+"/role",admin,"{\"role\":\"admin\"}"),200);
        String issuer=store.createSession("viewer",List.of(id));String code=data(call("POST","/v1/pairings",issuer,"{}"),201).get("code").getAsString();
        data(call("PATCH","/v1/members/"+id+"/role",admin,"{\"role\":\"member\"}"),200);
        assertEquals(401,call("POST","/v1/pairings/claim","none","{\"code\":\""+code+"\"}").status);
    }
    @Test public void invitationCannotRestoreATargetMembersOldAdminRole() {
        String id=member("邀请目标");data(call("PATCH","/v1/members/"+id+"/role",admin,"{\"role\":\"admin\"}"),200);
        String code=data(call("POST","/v1/pairings",admin,"{\"role\":\"admin\",\"member_id\":\""+id+"\"}"),201).get("code").getAsString();
        data(call("PATCH","/v1/members/"+id+"/role",admin,"{\"role\":\"member\"}"),200);
        String token=data(call("POST","/v1/pairings/claim","none","{\"code\":\""+code+"\"}"),201).get("token").getAsString();
        assertEquals("member",data(call("GET","/v1/me",token,""),200).get("role").getAsString());
    }
    @Test public void remoteAdminInvitationCreatesDistinctIdentityInsteadOfSharingTerminalOwner() {
        String owner=data(call("GET","/v1/me",admin,""),200).get("account_id").getAsString();
        String code=data(call("POST","/v1/pairings",admin,"{\"role\":\"admin\"}"),201).get("code").getAsString();
        String token=data(call("POST","/v1/pairings/claim","none","{\"code\":\""+code+"\"}"),201).get("token").getAsString();
        JsonObject me=data(call("GET","/v1/me",token,""),200);assertEquals("admin",me.get("role").getAsString());assertNotEquals(owner,me.get("account_id").getAsString());
    }
}
