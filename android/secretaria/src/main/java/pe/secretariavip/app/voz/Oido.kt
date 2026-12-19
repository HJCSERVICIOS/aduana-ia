package pe.secretariavip.app.voz

import android.content.Context
import com.k2fsa.sherpa.onnx.OfflineModelConfig
import com.k2fsa.sherpa.onnx.OfflineRecognizer
import com.k2fsa.sherpa.onnx.OfflineRecognizerConfig
import com.k2fsa.sherpa.onnx.OfflineWhisperModelConfig
import com.k2fsa.sherpa.onnx.SileroVadModelConfig
import com.k2fsa.sherpa.onnx.Vad
import com.k2fsa.sherpa.onnx.VadModelConfig

/**
 * El oído de la secretaria, TODO dentro del celular (sin internet, el audio no sale del teléfono):
 * 1. sherpa-onnx con Silero VAD separa los pedazos donde alguien habla.
 * 2. Whisper (sherpa-onnx) pasa a texto en español: la ORDEN después de que [Oreja] (Vosk) la despierta, o
 *    cada frase cuando se usa Whisper de respaldo (nombre que Vosk no conoce).
 * Prueba en PC (19-dic, Whisper tiny int8, 2 hilos): 0,1 a 0,4 s por frase de 1 a 4 s.
 */
class Oido(c: Context) {
    companion object {
        const val MUESTREO = 16_000
    }

    private val vad = Vad(
        null,
        VadModelConfig(
            sileroVadModelConfig = SileroVadModelConfig(
                model = Modelos.ruta(c, Modelos.VAD),
                threshold = 0.5f,
                minSilenceDuration = 0.5f,   // medio segundo callado = terminó la frase
                minSpeechDuration = 0.3f,    // golpes y ruidos cortos no despiertan a Whisper
                windowSize = 512,
                maxSpeechDuration = 10f,     // una orden larga se corta en pedazos de 10 s
            ),
            sampleRate = MUESTREO,
            numThreads = 1,
        ),
    )

    private val whisper = OfflineRecognizer(
        null,
        OfflineRecognizerConfig(
            modelConfig = OfflineModelConfig(
                whisper = OfflineWhisperModelConfig(
                    encoder = Modelos.ruta(c, Modelos.ENCODER),
                    decoder = Modelos.ruta(c, Modelos.DECODER),
                    language = "es",
                    task = "transcribe",
                    tailPaddings = 500,
                ),
                tokens = Modelos.ruta(c, Modelos.TOKENS),
                modelType = "whisper",
                numThreads = 2,
            ),
        ),
    )

    /** Recibe audio del micrófono (16 kHz, -1..1) y devuelve las frases que terminaron, ya en texto. */
    fun oir(muestras: FloatArray): List<String> = pedazos(muestras).map { transcribir(it) }.filter { it.isNotBlank() }

    /** Solo corta: devuelve el audio de las frases que terminaron, SIN pasarlas a texto (no gasta Whisper). */
    fun pedazos(muestras: FloatArray): List<FloatArray> {
        vad.acceptWaveform(muestras)
        val salida = mutableListOf<FloatArray>()
        while (!vad.empty()) {
            salida += vad.front().samples
            vad.pop()
        }
        return salida
    }

    /** ¿Alguien está hablando ahora mismo? (para no cortar la orden a la mitad). */
    fun hablando(): Boolean = vad.isSpeechDetected()

    /** Olvida lo que estaba oyendo (por ejemplo, mientras la secretaria habla, para no oírse a sí misma). */
    fun olvidar() = vad.clear()

    fun transcribir(pedazo: FloatArray): String {
        val s = whisper.createStream()
        return try {
            s.acceptWaveform(pedazo, MUESTREO)
            whisper.decode(s)
            whisper.getResult(s).text.trim()
        } finally {
            s.release()
        }
    }

    fun cerrar() {
        vad.release()
        whisper.release()
    }
}
