package com.familyhealth.edge.core;
import org.junit.Test;
import javax.crypto.KeyGenerator;
import java.io.*;
import java.nio.charset.StandardCharsets;
import static org.junit.Assert.*;

public class TransportTest {
    @Test public void encryptedPayloadRoundTripsAndRejectsTampering() throws Exception {
        KeyGenerator generator=KeyGenerator.getInstance("AES"); generator.init(256);
        AesPayloadCipher cipher=new AesPayloadCipher(generator.generateKey());
        String encrypted=cipher.encrypt("{\"value\":72}");
        assertFalse("payload must be encrypted",encrypted.contains("value"));
        assertEquals("{\"value\":72}",cipher.decrypt(encrypted));
        String modified=(encrypted.charAt(0)=='A'?"B":"A")+encrypted.substring(1);
        try{cipher.decrypt(modified);fail("tampering must fail");}catch(IllegalStateException expected){}
        assertNotEquals(encrypted,cipher.encrypt("{\"value\":72}"));
    }
    @Test public void duplicateLengthAndTransferEncodingAreRejectedBeforeDispatch() throws Exception {
        String request="POST /v1/members HTTP/1.1\r\nContent-Length: 2\r\nContent-Length: 2\r\n\r\n{}";
        assertTrue(exchange(request).startsWith("HTTP/1.1 400 "));
        assertTrue(exchange("POST /v1/members HTTP/1.1\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n").startsWith("HTTP/1.1 400 "));
    }
    @Test public void oversizedBodyIsRejectedWithoutReadingIt() throws Exception {
        assertTrue(exchange("POST /v1/members HTTP/1.1\r\nContent-Length: 9999999\r\n\r\n").startsWith("HTTP/1.1 413 "));
    }
    private String exchange(String request) throws IOException {
        ByteArrayOutputStream output=new ByteArrayOutputStream();
        HttpTransport.handle(new ByteArrayInputStream(request.getBytes(StandardCharsets.US_ASCII)),output,null);
        return output.toString(StandardCharsets.UTF_8);
    }
}
