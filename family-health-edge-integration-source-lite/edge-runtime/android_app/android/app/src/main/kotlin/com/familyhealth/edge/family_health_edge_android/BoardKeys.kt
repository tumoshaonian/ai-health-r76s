package com.familyhealth.edge.terminal

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import com.familyhealth.edge.core.AesPayloadCipher
import java.math.BigInteger
import java.net.Socket
import java.security.*
import java.security.cert.X509Certificate
import java.util.Date
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.net.ssl.*
import javax.security.auth.x500.X500Principal

internal class BoardKeys {
    private val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
    fun cipher(): AesPayloadCipher {
        val alias = "family-health-records-v1"
        if (!store.containsAlias(alias)) KeyGenerator.getInstance("AES", "AndroidKeyStore").apply {
            init(KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setKeySize(256).setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build())
            generateKey()
        }
        return AesPayloadCipher(store.getKey(alias, null) as SecretKey)
    }
    fun tls(): Pair<SSLContext, String> {
        // Conscrypt performs raw RSA private-key operations for TLS authentication.
        // Key authorizations are immutable, so use a new TLS alias; data AES alias is unchanged.
        val alias = "family-health-https-v2"
        if (!store.containsAlias(alias)) KeyPairGenerator.getInstance("RSA", "AndroidKeyStore").apply {
            initialize(KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_SIGN or KeyProperties.PURPOSE_VERIFY or KeyProperties.PURPOSE_DECRYPT)
                .setKeySize(2048).setDigests(KeyProperties.DIGEST_NONE, KeyProperties.DIGEST_SHA256, KeyProperties.DIGEST_SHA384, KeyProperties.DIGEST_SHA512)
                .setSignaturePaddings(KeyProperties.SIGNATURE_PADDING_RSA_PKCS1, KeyProperties.SIGNATURE_PADDING_RSA_PSS)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE, KeyProperties.ENCRYPTION_PADDING_RSA_PKCS1)
                .setCertificateSubject(X500Principal("CN=family-health-terminal"))
                .setCertificateSerialNumber(BigInteger.ONE).setCertificateNotBefore(Date(System.currentTimeMillis() - 86400000))
                .setCertificateNotAfter(Date(System.currentTimeMillis() + 10L * 365 * 86400000)).build())
            generateKeyPair()
        }
        val privateKey = store.getKey(alias, null) as PrivateKey
        val chain = arrayOf(store.getCertificate(alias) as X509Certificate)
        val manager = object : X509ExtendedKeyManager() {
            override fun getClientAliases(type: String?, issuers: Array<out Principal>?): Array<String>? = null
            override fun chooseClientAlias(types: Array<out String>?, issuers: Array<out Principal>?, socket: Socket?): String? = null
            override fun getServerAliases(type: String?, issuers: Array<out Principal>?): Array<String>? = if (type?.startsWith("RSA") == true) arrayOf(alias) else null
            override fun chooseServerAlias(type: String?, issuers: Array<out Principal>?, socket: Socket?): String? = getServerAliases(type, issuers)?.firstOrNull()
            override fun chooseEngineServerAlias(type: String?, issuers: Array<out Principal>?, engine: SSLEngine?): String? = chooseServerAlias(type, issuers, null)
            override fun getCertificateChain(selected: String?): Array<X509Certificate>? = if (selected == alias) chain else null
            override fun getPrivateKey(selected: String?): PrivateKey? = if (selected == alias) privateKey else null
        }
        val context = SSLContext.getInstance("TLS").apply { init(arrayOf(manager), null, SecureRandom()) }
        val fingerprint = MessageDigest.getInstance("SHA-256").digest(chain[0].encoded).joinToString("") { "%02x".format(it.toInt() and 255) }
        return context to fingerprint
    }
}
