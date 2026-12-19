package pe.secretariavip.app

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Guarda la llave de sesión cifrada con una clave AES que vive dentro del chip de seguridad
 * del celular (Android Keystore) y que no se puede sacar del teléfono.
 * Si alguien copia los archivos de la app, solo ve texto cifrado.
 */
class Cofre(contexto: Context) {
    private val prefs = contexto.getSharedPreferences("cofre", Context.MODE_PRIVATE)

    private fun clave(): SecretKey {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (ks.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        gen.init(
            KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        )
        return gen.generateKey()
    }

    fun guardar(nombre: String, valor: String) {
        val c = Cipher.getInstance("AES/GCM/NoPadding").apply { init(Cipher.ENCRYPT_MODE, clave()) }
        val cifrado = c.doFinal(valor.toByteArray())
        val junto = c.iv + cifrado
        prefs.edit().putString(nombre, Base64.encodeToString(junto, Base64.NO_WRAP)).apply()
    }

    fun leer(nombre: String): String? {
        val junto = prefs.getString(nombre, null)?.let { Base64.decode(it, Base64.NO_WRAP) } ?: return null
        return try {
            val c = Cipher.getInstance("AES/GCM/NoPadding")
            c.init(Cipher.DECRYPT_MODE, clave(), GCMParameterSpec(128, junto, 0, 12))
            String(c.doFinal(junto, 12, junto.size - 12))
        } catch (e: Exception) {
            borrar(nombre)   // clave cambiada o datos dañados: que vuelva a entrar
            null
        }
    }

    fun borrar(nombre: String) = prefs.edit().remove(nombre).apply()

    companion object {
        private const val ALIAS = "secretaria-vip-cofre"
        const val LLAVE = "llave"
    }
}
