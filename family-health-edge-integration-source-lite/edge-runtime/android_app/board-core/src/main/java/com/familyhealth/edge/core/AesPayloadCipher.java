package com.familyhealth.edge.core;
import javax.crypto.SecretKey;
import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.Base64;
public final class AesPayloadCipher implements PayloadCipher {
    private final SecretKey key;
    public AesPayloadCipher(SecretKey key) { this.key=key; }
    public String encrypt(String text) {
        try {
            Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding"); cipher.init(Cipher.ENCRYPT_MODE,key);
            byte[] iv=cipher.getIV(),encrypted=cipher.doFinal(text.getBytes(StandardCharsets.UTF_8));
            return Base64.getEncoder().encodeToString(ByteBuffer.allocate(1+iv.length+encrypted.length).put((byte)iv.length).put(iv).put(encrypted).array());
        } catch(Exception error) { throw new IllegalStateException("PAYLOAD_ENCRYPT_FAILED",error); }
    }
    public String decrypt(String text) {
        try {
            ByteBuffer buffer=ByteBuffer.wrap(Base64.getDecoder().decode(text)); int length=buffer.get()&255;
            if(length!=12||buffer.remaining()<length+16) throw new IllegalArgumentException();
            byte[] iv=new byte[length]; buffer.get(iv); byte[] encrypted=new byte[buffer.remaining()]; buffer.get(encrypted);
            Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding"); cipher.init(Cipher.DECRYPT_MODE,key,new GCMParameterSpec(128,iv));
            return new String(cipher.doFinal(encrypted),StandardCharsets.UTF_8);
        } catch(Exception error) { throw new IllegalStateException("PAYLOAD_DECRYPT_FAILED",error); }
    }
}
