package com.familyhealth.edge.core;
public interface PayloadCipher {
    String encrypt(String text);
    String decrypt(String text);
}
