package pe.secretariavip.app.voz

import android.content.Context
import org.json.JSONArray
import pe.secretariavip.app.BuildConfig
import java.io.File
import java.net.URL
import java.security.MessageDigest
import javax.net.ssl.HttpsURLConnection

/**
 * Los modelos de voz (Silero VAD + Whisper, ~104 MB) NO van dentro de la APK: así la APK que se manda por
 * WhatsApp sigue liviana. Se bajan una sola vez de NUESTRO servidor (/app/modelos/...) y se revisa el sha256
 * de cada archivo antes de usarlo; si no coincide, se borra. Viven en la carpeta privada de la app.
 */
object Modelos {
    data class Archivo(val nombre: String, val sha256: String, val bytes: Long)

    const val VAD = "silero_vad.onnx"
    const val ENCODER = "whisper-encoder.int8.onnx"
    const val DECODER = "whisper-decoder.int8.onnx"
    const val TOKENS = "whisper-tokens.txt"
    private val NECESARIOS = setOf(VAD, ENCODER, DECODER, TOKENS)
    private val NOMBRE_SEGURO = Regex("[a-z0-9][a-z0-9._-]{0,80}\\.(onnx|txt)")

    fun carpeta(c: Context): File = File(c.filesDir, "modelos").apply { mkdirs() }
    fun ruta(c: Context, nombre: String): String = File(carpeta(c), nombre).absolutePath

    fun leerLista(json: JSONArray): List<Archivo> = (0 until json.length()).map {
        val o = json.getJSONObject(it)
        Archivo(o.getString("archivo"), o.getString("sha256").lowercase(), o.getLong("bytes"))
    }.filter { NOMBRE_SEGURO.matches(it.nombre) }

    /** ¿Ya están los 4 archivos verificados? (se guarda el sha de cada uno al bajarlo: no se re-lee 100 MB). */
    fun listos(c: Context): Boolean {
        val p = c.getSharedPreferences("modelos", Context.MODE_PRIVATE)
        return NECESARIOS.all { n -> File(carpeta(c), n).let { it.isFile && p.getLong("$n.bytes", -1) == it.length() } }
    }

    /** Cuántos bytes faltan bajar (para avisar «son 104 MB, mejor con wifi»). */
    fun faltan(c: Context, lista: List<Archivo>): Long {
        val p = c.getSharedPreferences("modelos", Context.MODE_PRIVATE)
        return lista.filter { p.getString("${it.nombre}.sha", "") != it.sha256 || !File(carpeta(c), it.nombre).isFile }
            .sumOf { it.bytes }
    }

    /** Baja lo que falte o haya cambiado. progreso(bajado, total) en bytes. Lanza excepción si algo falla. */
    fun asegurar(c: Context, lista: List<Archivo>, progreso: (Long, Long) -> Unit) {
        require(lista.map { it.nombre }.toSet().containsAll(NECESARIOS)) { "El servidor no tiene los modelos de voz" }
        val p = c.getSharedPreferences("modelos", Context.MODE_PRIVATE)
        val pendientes = lista.filter { p.getString("${it.nombre}.sha", "") != it.sha256 || !File(carpeta(c), it.nombre).isFile }
        val total = pendientes.sumOf { it.bytes }
        var hecho = 0L
        for (a in pendientes) {
            val destino = File(carpeta(c), a.nombre)
            val parcial = File(carpeta(c), a.nombre + ".parte")
            val sha = MessageDigest.getInstance("SHA-256")
            val con = URL(BuildConfig.SERVIDOR + "/app/modelos/" + a.nombre).openConnection() as HttpsURLConnection
            con.connectTimeout = 15_000
            con.readTimeout = 60_000
            try {
                if (con.responseCode != 200) throw IllegalStateException("No se pudo bajar ${a.nombre} (${con.responseCode})")
                con.inputStream.use { entrada ->
                    parcial.outputStream().use { salida ->
                        val buf = ByteArray(1 shl 16)
                        while (true) {
                            val n = entrada.read(buf)
                            if (n < 0) break
                            salida.write(buf, 0, n)
                            sha.update(buf, 0, n)
                            hecho += n
                            progreso(hecho, total)
                        }
                    }
                }
            } finally {
                con.disconnect()
            }
            val obtenido = sha.digest().joinToString("") { "%02x".format(it) }
            if (obtenido != a.sha256) {
                parcial.delete()
                throw SecurityException("El archivo ${a.nombre} llegó dañado o cambiado. Intente de nuevo.")
            }
            if (!parcial.renameTo(destino)) throw IllegalStateException("No se pudo guardar ${a.nombre}")
            p.edit().putString("${a.nombre}.sha", a.sha256).putLong("${a.nombre}.bytes", destino.length()).apply()
        }
    }
}
