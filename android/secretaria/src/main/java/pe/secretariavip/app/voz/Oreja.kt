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
 * La palabra clave es «secretaria» (o «secretario»); el nombre es secundario (Héctor 19-dic 13:49). Para no
 * despertarse con «la secretaria del colegio», tiene que ser la PRIMERA palabra de lo que dijo después de una
 * pausa (Vosk separa por pausas), con «oye», «a ver», «hola» permitidos antes.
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

        private val ANTES = setOf("oye", "hola", "a", "ver", "ya", "bueno", "mire", "oiga")

        /** Lista cerrada: las dos palabras clave, su nombre (si Vosk lo conoce) y las parecidas para descartar. */
        fun gramatica(nombre: String): String {
            val propias = nombre.split(" ").filter { it.isNotBlank() }.map { llano(it) }
            val lista = (listOf("secretaria", "secretario") + propias + PARECIDAS + COMUNES + ANTES).distinct()
            return JSONArray(lista + "[unk]").toString()
        }
    }

    private val modelo = Model(Modelos.carpetaVosk(c).absolutePath)
    private val rec = Recognizer(modelo, Oido.MUESTREO.toFloat(), gramatica(nombre)).apply { setWords(true) }
    private val clave = llano(palabra.ifBlank { "secretaria" }).dropLast(1)   // «secretari»: secretaria y secretario

    /** Recibe audio crudo del micrófono. true = la frase que acaba de terminar EMPIEZA con «secretaria». */
    fun oyo(crudo: ShortArray, n: Int): Boolean {
        if (!rec.acceptWaveForm(crudo, n)) return false
        return revisar(rec.result)
    }

    private fun revisar(json: String): Boolean {
        val palabras = JSONObject(json).optJSONArray("result") ?: return false
        var i = 0
        while (i < palabras.length() && i < 3 && llano(palabras.getJSONObject(i).optString("word")) in ANTES) i++
        if (i >= palabras.length()) return false
        val w = palabras.getJSONObject(i)
        val dicha = llano(w.optString("word"))
        return (dicha == clave + "a" || dicha == clave + "o") && w.optDouble("conf", 0.0) >= CONFIANZA
    }

    fun cerrar() {
        rec.close()
        modelo.close()
    }
}
