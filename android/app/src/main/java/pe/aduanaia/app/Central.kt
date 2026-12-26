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

    fun plan(): EstadoPlan = pedir("/plan", null)

    fun elegir(clave: String): EstadoPlan =
        pedir("/plan", JSONObject().put("plan", clave).put("acepta_reglas", true))

    fun desafiliar(): EstadoPlan = pedir("/plan/desafiliar", JSONObject())

    /** Cambia el código de compra por la llave de este teléfono y deja la app conectada. */
    fun activar(celular: String, codigo: String): EstadoPlan {
        val r = JSONObject(enviar(ajustes.servidorUrl.ifEmpty { SERVIDOR }, "/activar",
            JSONObject().put("celular", celular).put("codigo", codigo)))
        if (ajustes.servidorUrl.isEmpty()) ajustes.servidorUrl = SERVIDOR
        ajustes.servidorToken = r.getString("token")
        r.optString("numero_aduana").let { if (it.isNotEmpty()) ajustes.numeroAduana = it }
        val plan = r.getJSONObject("plan").toString()
        ajustes.planGuardado = plan
        return leer(plan)
    }

    private fun pedir(ruta: String, cuerpo: JSONObject?): EstadoPlan {
        val texto = enviar(ajustes.servidorUrl, ruta, cuerpo)
        ajustes.planGuardado = texto
        return leer(texto)
    }

    private fun enviar(servidor: String, ruta: String, cuerpo: JSONObject?): String {
        val (codigo, texto) = try {
            val c = URL("$servidor$ruta").openConnection() as HttpURLConnection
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
        if (codigo !in 200..299) {
            val detalle = runCatching { JSONObject(texto).get("detail") as? String }.getOrNull()
            throw Falla(detalle ?: "La central respondió $codigo.")
        }
        return texto
    }

    companion object {
        const val SERVIDOR = "https://aduana.paenchanchar.com"

        fun leer(texto: String): EstadoPlan = JSONObject(texto).let {
            EstadoPlan(
                plan = it.getString("plan"),
                vencido = it.getBoolean("vencido"),
                vence = it.getString("vence"),
                pendiente = it.getString("pendiente"),
                tope = it.getInt("troleadas_tope"),
                quedan = it.getInt("troleadas_quedan"),
                activado = it.optBoolean("activado"),
                garantiaHasta = it.optString("garantia_hasta"),
                regaloHasta = it.optString("regalo_hasta"),
                regaloHoy = it.optBoolean("regalo_hoy"),
                renueva = it.optBoolean("renueva", true),
                devolucion = it.optDouble("devolucion", 0.0),
            )
        }
    }
}
