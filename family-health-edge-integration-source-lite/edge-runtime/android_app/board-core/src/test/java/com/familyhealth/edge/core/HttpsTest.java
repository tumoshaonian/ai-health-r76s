package com.familyhealth.edge.core;

import org.junit.Test;
import javax.net.ssl.*;
import java.nio.file.*;
import java.net.*;
import java.io.*;
import java.security.*;
import java.util.*;
import static org.junit.Assert.*;

public class HttpsTest {
    @Test public void realTlsSocketServesCommittedDataAndRejectsRevokedToken() throws Exception {
        Path database=Files.createTempFile("https-test-", ".db");
        Sql sql=new EdgeStoreTest.JdbcSql(database);
        KeyStore keys=KeyStore.getInstance("PKCS12");
        try(InputStream input=Files.newInputStream(Path.of(System.getProperty("test.keystore")))) { keys.load(input,"test-only".toCharArray()); }
        KeyManagerFactory km=KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm()); km.init(keys,"test-only".toCharArray());
        TrustManagerFactory tm=TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm()); tm.init(keys);
        SSLContext context=SSLContext.getInstance("TLS"); context.init(km.getKeyManagers(),tm.getTrustManagers(),null);
        EdgeStore store=new EdgeStore(sql,new AesPayloadCipher(new javax.crypto.spec.SecretKeySpec(new byte[32],"AES")),System::currentTimeMillis);
        EdgeApi api=new EdgeApi(store,new Capture(store));
        String code=api.setup().factoryMaterial().get("code").getAsString();
        String member=store.createMember("真实 TLS 接口测试").get("member_id").getAsString();
        store.device("watch-a","手表"); store.bind("watch-a",member);
        store.save(new HeartSample("watch-a","one",store.now(),72,"device"),true);
        String token=store.createSession("admin",List.of());
        try(TlsEndpoint endpoint=new TlsEndpoint(context,api,InetAddress.getLoopbackAddress(),0)) {
            assertTrue("TLS endpoint must listen on a real socket",endpoint.port()>0);
            String fingerprint=HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                .digest(keys.getCertificate(keys.aliases().nextElement()).getEncoded()));
            String nonce=EdgeStore.randomToken();
            javax.crypto.Mac mac=javax.crypto.Mac.getInstance("HmacSHA256");
            mac.init(new javax.crypto.spec.SecretKeySpec(code.getBytes(java.nio.charset.StandardCharsets.US_ASCII),"HmacSHA256"));
            String proof=HexFormat.of().formatHex(mac.doFinal(("family-health-lan-pair-v1\n"+nonce+"\n"+store.terminalId()+"\n"+fingerprint)
                .getBytes(java.nio.charset.StandardCharsets.US_ASCII)));
            String status=exchange(context,endpoint.port(),"/v1/setup/status?pairing_nonce="+nonce,"");
            assertTrue(status.contains("\"pairing_proof\":\""+proof+"\""));
            assertFalse(status.contains(code));
            assertTrue(exchange(context,endpoint.port(),"/v1/setup/status?pairing_nonce=invalid","").startsWith("HTTP/1.1 400 "));
            String response=exchange(context,endpoint.port(),"/v1/members/"+member+"/measurements",token);
            assertTrue(response.startsWith("HTTP/1.1 200 ")); assertTrue(response.contains("\"value\":72")); assertTrue(response.contains(member));
            try(SSLSocket stream=(SSLSocket)context.getSocketFactory().createSocket(InetAddress.getLoopbackAddress(),endpoint.port())) {
                stream.setSoTimeout(5000);stream.startHandshake();
                stream.getOutputStream().write(("GET /v1/events?after=0 HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer "+token+"\r\nConnection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n").getBytes(java.nio.charset.StandardCharsets.US_ASCII));
                InputStream input=stream.getInputStream();
                assertTrue("event service must upgrade over TLS",line(input).startsWith("HTTP/1.1 101 "));
                while(!line(input).isEmpty()){}
                assertTrue(new String(frame(input),java.nio.charset.StandardCharsets.UTF_8).contains("measurement.created"));
                store.revoke(token);
                int opcode=input.read();assertEquals("revoked event stream must be closed",8,opcode&15);
            }
            assertTrue(exchange(context,endpoint.port(),"/v1/members",token).startsWith("HTTP/1.1 401 "));
        } finally { sql.close(); Files.deleteIfExists(database); }
    }
    private static String line(InputStream input) throws Exception {
        ByteArrayOutputStream output=new ByteArrayOutputStream();int b;
        while((b=input.read())>=0){if(b==13){assertEquals(10,input.read());return output.toString(java.nio.charset.StandardCharsets.US_ASCII);}output.write(b);}
        throw new EOFException();
    }
    private static byte[] frame(InputStream input) throws Exception {
        assertEquals(1,input.read()&15);int length=input.read()&127;
        if(length==126)length=(input.read()<<8)|input.read();
        byte[] payload=input.readNBytes(length);assertEquals(length,payload.length);return payload;
    }
    private String exchange(SSLContext context,int port,String path,String token) throws Exception {
        try(SSLSocket socket=(SSLSocket)context.getSocketFactory().createSocket(InetAddress.getLoopbackAddress(),port)) {
            socket.setSoTimeout(5000); socket.startHandshake();
            socket.getOutputStream().write(("GET "+path+" HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer "+token+"\r\n\r\n").getBytes(java.nio.charset.StandardCharsets.US_ASCII));
            return new String(socket.getInputStream().readAllBytes(),java.nio.charset.StandardCharsets.UTF_8);
        }
    }
}
