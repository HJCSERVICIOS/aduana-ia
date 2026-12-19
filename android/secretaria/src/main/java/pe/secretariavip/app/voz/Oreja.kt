package pe.secretariavip.app.voz

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import org.vosk.Model
import org.vosk.Recognizer
import java.io.File
import java.text.Normalizer

/**
 * Activación PRINCIPAL (decidido por Héctor el 19-dic tras la prueba): Vosk, modelo pequeño en español
 * (vosk-model-small-es-0.42, Apache 2.0), con una LISTA CERRADA de palabras.
 *
 * Prueba con 812 audios: 97 % de aciertos en silencio, 87 % con ruido, 0,8 % de falsas alarmas y ninguna en
 * 45 min de conversación. Dos cosas que la prueba enseñó y aquí se respetan:
 * - La lista NO puede ser solo «secretaria laura» (se activaba con el 41 % de las trampas: «la secretaria
 *   lava», «Secretaria Clara»…). Necesita muchas palabras parecidas para tener dónde descartar.
 * - Filtro de confianza 0,9 en las dos palabras.
 * Vosk gasta poco: no transcribe, solo decide si oyó la frase. La orden la pasa a texto Whisper ([Oido]).
 */
class Oreja(c: Context, palabra: String, nombre: String) {
    companion object {
        const val CONFIANZA = 0.9

        // Las mismas de la prueba (investigacion/prueba-secretaria-laura/ev.py): parecidas + palabras comunes.
        private val PARECIDAS = ("secretaria secretario secreto secreta secretos secretaría la lava lavar lorena " +
            "lucía clara señorita señora lauro laureano maura aura laurel rara raro cara para ahora aurora rosa " +
            "sara marta carla paula paola karen milagros yesenia brayan jhonatan rosales ramírez céspedes se cree " +
            "tan es mi dile que me llame de salud mañana viene nueva hola oye a ver").split(" ")
        private val COMUNES = ("el los las un una y o pero porque cuando donde como quien cual qué yo tú usted él " +
            "ella nosotros ellos tu su nuestro este esta eso esto ser estar tener hacer ir venir decir dar saber " +
            "querer poder llamar llama llamo llamó hablar hora horas hoy ayer tarde noche día semana mes año sí no " +
            "bueno bien mal muy más menos todo nada algo alguien siempre nunca luego después antes aquí allí casa " +
            "trabajo oficina banco plata dinero señor don doña doctor doctora mamá papá hijo hija esposa esposo " +
            "amigo amiga vecino vecina jefe jefa cita citas reunión mensaje seguro seguros préstamo tarjeta plan " +
            "oferta promoción gracias por favor perdón disculpe oiga mire escuche espere momento minuto número " +
            "teléfono celular").split(" ")

        private fun llano(t: String) = Normalizer.normalize(t.lowercase(), Normalizer.Form.NFD)
            .replace(Regex("\\p{Mn}+"), "").trim()

        /** ¿Vosk conoce todas las palabras de la frase? Si no («Yuliana» rara), se usa Whisper de respaldo. */
        fun conoce(c: Context, frase: String): Boolean {
            val lista = File(Modelos.carpetaVosk(c), "graph/words.txt")
            if (!lista.isFile) return true   // modelos sin lista: se confía
            val buscadas = frase.split(" ").filter { it.isNotBlank() }.map { it.lowercase() }.toMutableSet()
            lista.bufferedReader().useLines { lineas ->
                for (l in lineas) {
                    buscadas.remove(l.substringBefore(' '))
                    if (buscadas.isEmpty()) return true
                }
            }
            return buscadas.isEmpty()
        }

        fun gramatica(frase: String): String {
            val propias = frase.split(" ").map { llano(it) }.toSet()
            val resto = (PARECIDAS + COMUNES).filter { llano(it) !in propias || it == "secretaria" || it == "secretario" }
            return JSONArray((listOf(frase) + resto.distinct() + "[unk]")).toString()
        }
    }

    private val frase = "$palabra $nombre".lowercase().trim()
    private val palabrasFrase = frase.split(" ").filter { it.isNotBlank() }.map { llano(it) }
    private val modelo = Model(Modelos.carpetaVosk(c).absolutePath)
    private val rec = Recognizer(modelo, Oido.MUESTREO.toFloat(), gramatica(frase)).apply { setWords(true) }

    /** Recibe audio crudo del micrófono. true = acaba de oír «secretaria + nombre» con confianza ≥ 0,9. */
    fun oyo(crudo: ShortArray, n: Int): Boolean {
        if (!rec.acceptWaveForm(crudo, n)) return false
        return revisar(rec.result)
    }

    private fun revisar(json: String): Boolean {
        val palabras = JSONObject(json).optJSONArray("result") ?: return false
        val lista = (0 until palabras.length()).map { palabras.getJSONObject(it) }
        val k = palabrasFrase.size
        for (i in 0..lista.size - k) {
            val tramo = lista.subList(i, i + k)
            if (tramo.map { llano(it.optString("word")) } == palabrasFrase &&
                tramo.all { it.optDouble("conf", 0.0) >= CONFIANZA }) return true
        }
        return false
    }

    fun cerrar() {
        rec.close()
        modelo.close()
    }
}
