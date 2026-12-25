package pe.aduanaia.app

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** Preferencias guardadas en el teléfono. */
class Ajustes(context: Context) {
    private val p = context.applicationContext.getSharedPreferences("aduana", Context.MODE_PRIVATE)

    var numeroAduana: String
        get() = p.getString("numero_aduana", "")!!
        set(v) = p.edit().putString("numero_aduana", v.trim()).apply()

    var listaNegra: Set<String>
        get() = p.getStringSet("lista_negra", emptySet())!!
        set(v) = p.edit().putStringSet("lista_negra", v.map { Filtro.normalizar(it) }.filter { it.isNotEmpty() }.toSet()).apply()

    var bloquearSerie500: Boolean
        get() = p.getBoolean("serie_500", false)
        set(v) = p.edit().putBoolean("serie_500", v).apply()

    var personaje: String
        get() = p.getString("personaje", "teofilo")!!
        set(v) = p.edit().putString("personaje", v).apply()

    var nivelPicardia: Int
        get() = p.getInt("picardia", 0)
        set(v) = p.edit().putInt("picardia", v).apply()

    var trolearCobranza: Boolean
        get() = p.getBoolean("trolear_cobranza", true)
        set(v) = p.edit().putBoolean("trolear_cobranza", v).apply()

    var trolearSpam: Boolean
        get() = p.getBoolean("trolear_spam", true)
        set(v) = p.edit().putBoolean("trolear_spam", v).apply()

    var minutosTroleo: Float
        get() = p.getFloat("minutos_troleo", 1f)
        set(v) = p.edit().putFloat("minutos_troleo", v).apply()

    var palabrasPermitidas: String
        get() = p.getString("palabras_ok", "pedido, delivery, obra")!!
        set(v) = p.edit().putString("palabras_ok", v).apply()

    var palabrasBloqueadas: String
        get() = p.getString("palabras_no", "préstamo, tarjeta de crédito, seguro, encuesta")!!
        set(v) = p.edit().putString("palabras_no", v).apply()

    var servidorUrl: String
        get() = p.getString("servidor", "")!!
        set(v) = p.edit().putString("servidor", v.trim().trimEnd('/')).apply()

    var servidorToken: String
        get() = p.getString("token", "")!!
        set(v) = p.edit().putString("token", v.trim()).apply()

    /** Contactos con broma y responsabilidad aceptada: número normalizado → nombre (el nombre no sale del teléfono). */
    val bromas: Map<String, String>
        get() {
            val o = JSONObject(p.getString("bromas", "{}")!!)
            return o.keys().asSequence().associateWith { o.getString(it) }
        }

    /** Bromas quitadas en el teléfono que el servidor todavía no sabe. */
    val bromasPorQuitar: Set<String>
        get() = p.getStringSet("bromas_por_quitar", emptySet())!!.toSet()

    /** Solo se llama cuando el servidor ya guardó la aceptación. */
    fun agregarBroma(numero: String, nombre: String) {
        p.edit().putString("bromas", JSONObject(bromas + (numero to nombre)).toString())
            .putStringSet("bromas_por_quitar", bromasPorQuitar - numero).apply()
    }

    fun quitarBroma(numero: String) {
        p.edit().putString("bromas", JSONObject(bromas - numero).toString())
            .putStringSet("bromas_por_quitar", bromasPorQuitar + numero).apply()
    }

    fun confirmarQuitadas(numeros: Set<String>) {
        p.edit().putStringSet("bromas_por_quitar", bromasPorQuitar - numeros).apply()
    }

    /** Últimas 50 decisiones del filtro, para mostrarlas en pantalla. */
    fun anotar(numero: String, veredicto: Veredicto) {
        val arr = JSONArray(p.getString("registro", "[]"))
        val hora = SimpleDateFormat("dd/MM HH:mm", Locale("es", "PE")).format(Date())
        val nueva = JSONArray().put(JSONObject().put("n", numero.ifEmpty { "oculto" }).put("v", veredicto.name).put("h", hora))
        for (i in 0 until minOf(arr.length(), 49)) nueva.put(arr.get(i))
        p.edit().putString("registro", nueva.toString()).apply()
    }

    fun registro(): List<String> {
        val arr = JSONArray(p.getString("registro", "[]"))
        val etiqueta = mapOf(
            "PASA" to "✅ pasó",
            "A_LA_ADUANA" to "🛃 a la Aduana",
            "BLOQUEADA" to "⛔ bloqueada",
        )
        return (0 until arr.length()).map {
            val o = arr.getJSONObject(it)
            "${o.getString("h")}  ${o.getString("n")}  ${etiqueta[o.getString("v")] ?: o.getString("v")}"
        }
    }

    fun comoJsonServidor(): JSONObject = JSONObject()
        .put("personaje", personaje)
        .put("nivel_picardia", nivelPicardia)
        .put("trolear_cobranza", trolearCobranza)
        .put("trolear_spam", trolearSpam)
        .put("minutos_max_troleo", minutosTroleo.toDouble())
        .put("lista_negra", JSONArray(listaNegra.toList()))
        .put("palabras_permitidas", JSONArray(separar(palabrasPermitidas)))
        .put("palabras_bloqueadas", JSONArray(separar(palabrasBloqueadas)))

    private fun separar(s: String) = s.split(",").map { it.trim() }.filter { it.isNotEmpty() }
}
