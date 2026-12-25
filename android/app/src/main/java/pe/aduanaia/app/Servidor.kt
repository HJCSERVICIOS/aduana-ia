package pe.aduanaia.app

import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/** Llamadas cortas al servidor de la Aduana. Usar fuera del hilo principal. */
object Servidor {

    fun configurado(ajustes: Ajustes) =
        Filtro.urlServidorValida(ajustes.servidorUrl) && ajustes.servidorToken.isNotEmpty()

    /** Devuelve el código HTTP, o -1 si no hubo conexión. */
    fun enviar(ajustes: Ajustes, ruta: String, cuerpo: JSONObject, esperaMs: Int = 8000): Int = try {
        val c = URL(ajustes.servidorUrl + ruta).openConnection() as HttpURLConnection
        c.requestMethod = "POST"
        c.connectTimeout = esperaMs
        c.readTimeout = esperaMs
        c.doOutput = true
        c.setRequestProperty("Content-Type", "application/json")
        c.setRequestProperty("X-Token", ajustes.servidorToken)
        c.outputStream.use { it.write(cuerpo.toString().toByteArray()) }
        val codigo = c.responseCode
        c.disconnect()
        codigo
    } catch (_: Exception) {
        -1
    }
}
