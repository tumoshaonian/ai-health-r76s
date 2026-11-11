package com.familyhealth.edge.terminal;

import android.content.Context;
import android.content.ContextWrapper;
import android.test.InstrumentationTestCase;
import com.familyhealth.edge.core.*;
import com.google.gson.JsonObject;
import java.io.*;
import java.net.InetAddress;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.cert.X509Certificate;
import java.util.UUID;
import javax.net.ssl.*;

/** Device-only checks; test data uses a separate database, never the household database. */
@SuppressWarnings("deprecation")
public class BoardOnDeviceTest extends InstrumentationTestCase {
    public void testAndroidKeystoreTlsProviderHandshake() throws Exception {
        SSLContext server=new BoardKeys().tls().getFirst();
        SSLContext client=SSLContext.getInstance("TLS");client.init(null,new TrustManager[]{new X509TrustManager(){
            public X509Certificate[] getAcceptedIssuers(){return new X509Certificate[0];}
            public void checkClientTrusted(X509Certificate[] c,String a){}
            public void checkServerTrusted(X509Certificate[] c,String a){}
        }},null);
        java.util.concurrent.atomic.AtomicReference<Throwable> failure=new java.util.concurrent.atomic.AtomicReference<>();
        try(SSLServerSocket listener=(SSLServerSocket)server.getServerSocketFactory().createServerSocket(0,1,InetAddress.getLoopbackAddress())) {
            listener.setSoTimeout(5000);
            Thread worker=new Thread(()->{try(SSLSocket socket=(SSLSocket)listener.accept()){socket.setSoTimeout(5000);socket.startHandshake();}catch(Throwable error){failure.set(error);}});
            worker.start();Throwable clientFailure=null;
            try(SSLSocket socket=(SSLSocket)client.getSocketFactory().createSocket(InetAddress.getLoopbackAddress(),listener.getLocalPort())){socket.setSoTimeout(5000);socket.startHandshake();}catch(Throwable error){clientFailure=error;}
            worker.join(6000);
            if(failure.get()!=null)throw new AssertionError("Android server TLS provider rejected Keystore identity",failure.get());
            if(clientFailure!=null)throw new AssertionError("Android client TLS failed",clientFailure);
        }
    }
    public void testServiceOwnedIsolateRunsOriginalDartRulesWithoutActivity() throws Exception {
        DartAnalysis analyzer=new DartAnalysis(getInstrumentation().getTargetContext());
        analyzer.start();
        try {
            JsonObject record=new JsonObject();record.addProperty("member_id","instrumentation-member");
            record.addProperty("metric","heart_rate");record.addProperty("value",72);record.addProperty("unit","bpm");
            record.addProperty("confirmed",true);record.addProperty("measured_at",EdgeStore.instant(System.currentTimeMillis()-60000));
            com.google.gson.JsonArray records=new com.google.gson.JsonArray();records.add(record);
            JsonObject input=new JsonObject();input.addProperty("member_id","instrumentation-member");input.addProperty("now",EdgeStore.instant(System.currentTimeMillis()));input.add("records",records);
            JsonObject result=null;
            for(int attempt=0;attempt<120;attempt++) {
                try {result=analyzer.evaluate(input);break;}
                catch(ApiError error) {if(!error.code.equals("ANALYSIS_NOT_READY"))throw error;Thread.sleep(500);}
            }
            assertNotNull("service-owned Dart worker must become ready without opening an Activity",result);
            assertEquals("instrumentation-member",result.get("member_id").getAsString());
            assertEquals("health-management-reference-and-trend-v0.1",result.get("rule_version").getAsString());
            assertEquals(72,result.getAsJsonArray("measurements").get(0).getAsJsonObject().get("value").getAsInt());
            assertTrue(result.get("diagnosis").isJsonNull());assertFalse(result.get("product_release_allowed").getAsBoolean());
        } finally {analyzer.close();}
    }
    public void testAndroidKeystoreEncryptionSurvivesDatabaseReopen() throws Exception {
        Context base=getInstrumentation().getTargetContext();
        File file=new File(base.getCacheDir(),"board-test-"+UUID.randomUUID()+".db");
        Context isolated=new ContextWrapper(base){@Override public File getDatabasePath(String ignored){return file;}};
        AndroidSql sql=new AndroidSql(isolated);
        try {
            AesPayloadCipher cipher=new BoardKeys().cipher();
            EdgeStore store=new EdgeStore(sql,cipher,System::currentTimeMillis);
            String member=store.createMember("instrumentation member").get("member_id").getAsString();
            store.device("test-watch","instrumentation device");store.bind("test-watch",member);
            long measuredAt=System.currentTimeMillis();
            for(int pass=0;pass<3;pass++) for(int i=0;i<100;i++) store.save(new HeartSample("test-watch","sample-"+i,measuredAt,72,"device"),true);
            assertEquals(100,store.measurements(member,200,null).size());
            String payload=(String)sql.query("SELECT payload FROM measurements LIMIT 1").get(0).get("payload");
            assertFalse(payload.contains("heart_rate"));
            sql.close();sql=new AndroidSql(isolated);
            EdgeStore reopened=new EdgeStore(sql,new BoardKeys().cipher(),System::currentTimeMillis);
            assertEquals(100,reopened.measurements(member,200,null).size());
            assertEquals(72,reopened.measurements(member,1,null).get(0).get("value").getAsInt());
        } finally {sql.close();file.delete();new File(file+"-wal").delete();new File(file+"-shm").delete();}
    }
    public void testAndroidKeystoreIdentityCompletesTlsHandshake() throws Exception {
        Context base=getInstrumentation().getTargetContext();
        File file=new File(base.getCacheDir(),"board-tls-test-"+UUID.randomUUID()+".db");
        Context isolated=new ContextWrapper(base){@Override public File getDatabasePath(String ignored){return file;}};
        AndroidSql sql=new AndroidSql(isolated);
        try {
            BoardKeys keys=new BoardKeys();
            kotlin.Pair<SSLContext,String> identity=keys.tls();
            EdgeStore store=new EdgeStore(sql,keys.cipher(),System::currentTimeMillis);
            EdgeApi api=new EdgeApi(store,new Capture(store));
            X509TrustManager pin=new X509TrustManager(){
                public X509Certificate[] getAcceptedIssuers(){return new X509Certificate[0];}
                public void checkClientTrusted(X509Certificate[] chain,String auth){throw new UnsupportedOperationException();}
                public void checkServerTrusted(X509Certificate[] chain,String auth) throws java.security.cert.CertificateException {
                    try {
                        byte[] digest=MessageDigest.getInstance("SHA-256").digest(chain[0].getEncoded());
                        StringBuilder actual=new StringBuilder();for(byte b:digest)actual.append(String.format(java.util.Locale.ROOT,"%02x",b&255));
                        if(!actual.toString().equals(identity.getSecond()))throw new java.security.cert.CertificateException("PIN_MISMATCH");
                    }catch(GeneralSecurityException error){throw new java.security.cert.CertificateException(error);}
                }
            };
            SSLContext client=SSLContext.getInstance("TLS");client.init(null,new TrustManager[]{pin},null);
            try(TlsEndpoint server=new TlsEndpoint(identity.getFirst(),api,InetAddress.getLoopbackAddress(),0);
                SSLSocket socket=(SSLSocket)client.getSocketFactory().createSocket(InetAddress.getLoopbackAddress(),server.port())) {
                socket.setSoTimeout(5000);socket.startHandshake();
                socket.getOutputStream().write("GET /v1/health HTTP/1.1\r\nHost: localhost\r\n\r\n".getBytes(StandardCharsets.US_ASCII));
                String status=new BufferedReader(new InputStreamReader(socket.getInputStream(),StandardCharsets.UTF_8)).readLine();
                assertTrue(status.startsWith("HTTP/1.1 200 "));
            }
        } finally {sql.close();file.delete();new File(file+"-wal").delete();new File(file+"-shm").delete();}
    }
}
