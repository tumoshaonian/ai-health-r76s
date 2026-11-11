package com.familyhealth.edge.core;
import com.google.gson.*;
import org.junit.*;
import java.nio.file.*;
import java.util.*;
import static org.junit.Assert.*;

public class LabApiTest {
    private Path file;private Sql sql;private EdgeStore store;private Capture capture;private EdgeApi api;
    private final long now=1800000000000L;
    @Before public void setup() throws Exception {
        file=Files.createTempFile("lab-api-", ".db");sql=new EdgeStoreTest.JdbcSql(file);
        store=new EdgeStore(sql,new PayloadCipher(){public String encrypt(String v){return v;}public String decrypt(String v){return v;}},()->now);
        capture=new Capture(store);api=new EdgeApi(store,capture);
    }
    @After public void close() throws Exception {sql.close();Files.deleteIfExists(file);}
    private EdgeApi.Reply request(String token,String body){return api.dispatch("POST","/v1/lab/samples",token==null?Map.of():Map.of("authorization","Bearer "+token),body);}
    @Test public void localLabListenerServesTheSameApiAndStaysOnLoopback() throws Exception {
        try(LabHttpEndpoint endpoint=new LabHttpEndpoint(api,0);
            java.net.Socket socket=new java.net.Socket("127.0.0.1",endpoint.port())) {
            assertTrue(endpoint.address().isLoopbackAddress());socket.setSoTimeout(5000);
            socket.getOutputStream().write("GET /v1/health HTTP/1.1\r\nHost: localhost\r\n\r\n".getBytes(java.nio.charset.StandardCharsets.US_ASCII));
            String line=new java.io.BufferedReader(new java.io.InputStreamReader(socket.getInputStream())).readLine();
            assertTrue(line.startsWith("HTTP/1.1 200 "));
        }
    }
    @Test public void boardHasNoTestInputRouteAndLabStillRequiresAdmin() {
        String admin=store.createSession("admin",List.of());
        assertEquals(404,request(admin,"{}").status);
        api.setTestInput(new LabInput(store,capture)::receive);
        assertEquals(401,request(null,"{}").status);
        assertEquals(403,request(store.createSession("viewer",List.of()),"{}").status);
    }
    @Test public void injectedSamplesStayPendingAndKeepSimulationLabelAfterConfirmationAndReopen() {
        api.setTestInput(new LabInput(store,capture)::receive);String admin=store.createSession("admin",List.of());
        String member=store.createMember("测试成员").get("member_id").getAsString();
        EdgeApi.Reply reply=request(admin,"{\"metric\":\"heart_rate\",\"value\":72,\"source_record_id\":\"sample-1\"}");
        assertEquals(202,reply.status);assertTrue(store.measurements(member,10,null).isEmpty());
        JsonObject pending=reply.body.getAsJsonObject("data");assertTrue(pending.get("simulated").getAsBoolean());
        assertEquals("lab_test_input",pending.get("source").getAsString());
        JsonObject saved=capture.confirm(pending.get("pending_id").getAsString(),member);
        assertTrue(saved.get("simulated").getAsBoolean());assertEquals("lab_test_input",saved.get("source").getAsString());
        EdgeStore reopened=new EdgeStore(sql,new PayloadCipher(){public String encrypt(String v){return v;}public String decrypt(String v){return v;}},()->now);
        assertTrue(reopened.measurements(member,1,null).get(0).get("simulated").getAsBoolean());
        assertEquals(400,request(admin,"{\"metric\":\"heart_rate\",\"value\":-1,\"source_record_id\":\"bad\"}").status);
    }
}
