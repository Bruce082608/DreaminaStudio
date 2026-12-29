package xyz.dreaminastudio.core.network

import android.content.Context
import android.content.SharedPreferences
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.nio.charset.StandardCharsets
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

class SavedLogin(val email: String = "", val password: String? = null)

interface TokenStore {
    fun getToken(): String?
    fun saveToken(token: String)
    fun clearToken()
}

interface LoginStore : TokenStore {
    fun savedLogin(server: String): SavedLogin
    fun saveLogin(server: String, email: String, password: String?)
    fun forgetPassword(server: String, email: String)
}

/**
 * Persists the JWT bearer token encrypted via Android Keystore AES-256-GCM
 * inside private SharedPreferences.
 */
class AndroidKeystoreTokenStore(context: Context) : LoginStore {

    private val prefs: SharedPreferences = context.applicationContext
        .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    @Synchronized
    override fun getToken(): String? = decrypt(KEY_ENCRYPTED_TOKEN)

    private fun decrypt(key: String, binding: String? = null): String? {
        val encoded = prefs.getString(key, null) ?: return null
        return try {
            val payload = Base64.decode(encoded, Base64.NO_WRAP)
            if (payload.size <= GCM_IV_LENGTH_BYTES) {
                prefs.edit().remove(key).apply()
                return null
            }
            val iv = payload.copyOfRange(0, GCM_IV_LENGTH_BYTES)
            val cipherText = payload.copyOfRange(GCM_IV_LENGTH_BYTES, payload.size)
            val cipher = Cipher.getInstance(TRANSFORMATION)
            cipher.init(Cipher.DECRYPT_MODE, getOrCreateSecretKey(), GCMParameterSpec(GCM_TAG_LENGTH_BITS, iv))
            binding?.let { cipher.updateAAD(it.toByteArray()) }
            val plain = cipher.doFinal(cipherText)
            String(plain, StandardCharsets.UTF_8).takeIf { it.isNotEmpty() }
        } catch (_: Exception) {
            prefs.edit().remove(key).apply()
            null
        }
    }

    @Synchronized
    override fun saveToken(token: String) {
        val trimmed = token.trim()
        if (trimmed.isEmpty()) {
            clearToken()
            return
        }
        prefs.edit().putString(KEY_ENCRYPTED_TOKEN, encrypt(trimmed)).apply()
    }

    private fun encrypt(value: String, binding: String? = null): String {
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateSecretKey())
        binding?.let { cipher.updateAAD(it.toByteArray()) }
        val iv = cipher.iv
        val encrypted = cipher.doFinal(value.toByteArray(StandardCharsets.UTF_8))
        val combined = ByteArray(iv.size + encrypted.size)
        System.arraycopy(iv, 0, combined, 0, iv.size)
        System.arraycopy(encrypted, 0, combined, iv.size, encrypted.size)
        return Base64.encodeToString(combined, Base64.NO_WRAP)
    }

    // Keep login preferences separate from the short-lived bearer token. Bind
    // ciphertext to both the selected API and the account, including after logout.
    @Synchronized
    override fun savedLogin(server: String): SavedLogin {
        val email = prefs.getString("email:$server", null) ?: return SavedLogin()
        return SavedLogin(email, decrypt("password:$server", "$server\u0000$email"))
    }

    @Synchronized
    override fun saveLogin(server: String, email: String, password: String?) {
        val encrypted = password?.let {
            runCatching { encrypt(it, "$server\u0000$email") }.getOrNull()
        }
        prefs.edit().putString("email:$server", email)
            .putString("password:$server", encrypted).apply()
    }

    @Synchronized
    override fun forgetPassword(server: String, email: String) {
        if (email.equals(prefs.getString("email:$server", null), ignoreCase = true)) {
            prefs.edit().remove("password:$server").apply()
        }
    }

    @Synchronized
    override fun clearToken() {
        prefs.edit().remove(KEY_ENCRYPTED_TOKEN).apply()
    }

    private fun getOrCreateSecretKey(): SecretKey {
        val keyStore = KeyStore.getInstance(ANDROID_KEYSTORE).apply { load(null) }
        val existing = keyStore.getKey(KEY_ALIAS, null) as? SecretKey
        if (existing != null) {
            return existing
        }
        val keyGenerator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, ANDROID_KEYSTORE)
        val spec = KeyGenParameterSpec.Builder(
            KEY_ALIAS,
            KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT,
        )
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256)
            .build()
        keyGenerator.init(spec)
        return keyGenerator.generateKey()
    }

    companion object {
        private const val ANDROID_KEYSTORE = "AndroidKeyStore"
        private const val KEY_ALIAS = "dreamina_studio_jwt_aes_key"
        private const val PREFS_NAME = "dreamina_native_auth_secure"
        private const val KEY_ENCRYPTED_TOKEN = "encrypted_jwt"
        private const val TRANSFORMATION = "AES/GCM/NoPadding"
        private const val GCM_IV_LENGTH_BYTES = 12
        private const val GCM_TAG_LENGTH_BITS = 128
    }
}
