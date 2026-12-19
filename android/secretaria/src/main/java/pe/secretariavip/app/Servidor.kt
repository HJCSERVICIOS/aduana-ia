package pe.secretariavip.app

import org.json.JSONObject
import java.io.File
import java.net.URL
import javax.net.ssl.HttpsURLConnection

/** Habla con nuestro servidor. Solo HTTPS: HttpsURLConnection falla si alguien intenta http. */
object Servidor {
    class Error(val codigo: Int, mensaje: String) : Exception(mensaje)

    private fun abrir(ruta: String, llave: String?): HttpsURLConnection {
        val c = URL(BuildConfig.SERVIDOR + ruta).openConnection() as HttpsURLConnection
        c.connectTimeout = 10_000
        c.readTimeout = 20_000
        if (llave != null) c.setRequestProperty("Authorization", "Bearer $llave")
        return c
    }

    private fun respuesta(c: HttpsURLConnection): JSONObject {
        val codigo = c.responseCode
        val texto = (if (codigo in 200..299) c.inputStream else c.errorStream)
            ?.bufferedReader()?.use { it.readText() }.orEmpty()
        if (codigo !in 200..299) {
            val detalle = runCatching { JSONObject(texto).optString("detail") }.getOrNull()
            throw Error(codigo, detalle?.takeIf { it.isNotBlank() } ?: "Error $codigo")
        }
        return JSONObject(texto)
    }

    fun get(ruta: String, llave: String? = null): JSONObject = respuesta(abrir(ruta, llave))

    fun post(ruta: String, cuerpo: JSONObject, llave: String? = null): JSONObject {
        val c = abrir(ruta, llave)
        c.requestMethod = "POST"
        c.doOutput = true
        c.setRequestProperty("Content-Type", "application/json")
        c.outputStream.use { it.write(cuerpo.toString().toByteArray()) }
        return respuesta(c)
    }

    fun descargar(ruta: String, destino: File) {
        val c = abrir(ruta, null)
        if (c.responseCode != 200) throw Error(c.responseCode, "No se pudo descargar")
        c.inputStream.use { entrada -> destino.outputStream().use { entrada.copyTo(it) } }
    }
}
