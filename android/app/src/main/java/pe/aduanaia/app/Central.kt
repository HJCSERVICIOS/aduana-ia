package pe.aduanaia.app

import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/** Conversación con la central sobre el plan. Bloquea: llamarla fuera del hilo de la pantalla. */
class Central(private val ajustes: Ajustes) {

    /** El mensaje se le muestra al usuario tal cual. */
    class Falla(mensaje: String) : Exception(mensaje)

    val conectada: Boolean
        get() = Filtro.urlServidorValida(ajustes.servidorUrl) && ajustes.servidorToken.isNotEmpty()

    fun plan(): EstadoPlan = pedir(null)

    fun elegir(clave: String): EstadoPlan =
        pedir(JSONObject().put("plan", clave).put("acepta_reglas", true))

    private fun pedir(cuerpo: JSONObject?): EstadoPlan {
        val (codigo, texto) = try {
            val c = URL("${ajustes.servidorUrl}/plan").openConnection() as HttpURLConnection
            try {
                c.connectTimeout = 8000
                c.readTimeout = 8000
                c.setRequestProperty("X-Token", ajustes.servidorToken)
                if (cuerpo != null) {
                    c.requestMethod = "POST"
                    c.doOutput = true
                    c.setRequestProperty("Content-Type", "application/json")
                    c.outputStream.use { it.write(cuerpo.toString().toByteArray()) }
                }
                val codigo = c.responseCode
                val flujo = if (codigo in 200..299) c.inputStream else c.errorStream
                codigo to (flujo?.bufferedReader()?.use { it.readText() } ?: "")
            } finally {
                c.disconnect()
            }
        } catch (e: Exception) {
            throw Falla("No se pudo conectar con la central. Revisa tu internet.")
        }
        if (codigo == 400) throw Falla(JSONObject(texto).optString("detail"))
        if (codigo !in 200..299) throw Falla("La central respondió $codigo.")
        ajustes.planGuardado = texto
        return leer(texto)
    }

    companion object {
        fun leer(texto: String): EstadoPlan = JSONObject(texto).let {
            EstadoPlan(
                plan = it.getString("plan"),
                vencido = it.getBoolean("vencido"),
                vence = it.getString("vence"),
                pendiente = it.getString("pendiente"),
                pruebaDisponible = it.getBoolean("prueba_disponible"),
                tope = it.getInt("troleadas_tope"),
                quedan = it.getInt("troleadas_quedan"),
            )
        }
    }
}
