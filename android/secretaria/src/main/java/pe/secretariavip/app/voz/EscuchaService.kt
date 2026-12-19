package pe.secretariavip.app.voz

import android.Manifest
import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.MediaRecorder
import android.media.ToneGenerator
import android.os.Build
import android.os.IBinder
import android.os.SystemClock
import android.speech.tts.TextToSpeech
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import org.json.JSONObject
import pe.secretariavip.app.Cofre
import pe.secretariavip.app.InicioActivity
import pe.secretariavip.app.R
import pe.secretariavip.app.Servidor
import java.util.Locale
import kotlin.concurrent.thread

/**
 * «Secretaria, recuérdame llamar a Pedro a las 3.» (o «Secretaria Laura, …»: el nombre es opcional)
 *
 * Servicio en primer plano con el aviso fijo «Secretaria escuchando» (Android 14 solo deja usar el micrófono
 * así, y solo si se enciende con la app abierta). Todo sin internet:
 * - PRINCIPAL: [Oreja] (Vosk, lista cerrada de palabras) decide si la frase EMPIEZA con «secretaria»
 *   (el nombre es opcional; Héctor 19-dic). Gasta poco.
 * - La orden la pasa a texto Whisper ([Oido]). Si Vosk no carga, Whisper hace todo y [Despertador] busca
 *   «secretaria» al inicio del texto (respaldo).
 * - Si la orden vino en la misma frase, la manda al servidor de una vez.
 * - Si solo la llamó, suena un tono y la SIGUIENTE frase (hasta 8 s) es la orden.
 * Al servidor (POST /app/orden) solo va el TEXTO de la orden, nunca el audio. Ella responde con su voz
 * (TextToSpeech del celular) y deja la respuesta en una notificación.
 */
class EscuchaService : Service(), TextToSpeech.OnInitListener {
    companion object {
        private const val TAG = "Escucha"
        private const val CANAL = "escucha"
        private const val CANAL_RESPUESTA = "respuestas"
        private const val AVISO_FIJO = 7001
        private const val AVISO_RESPUESTA = 7002
        private const val ESPERA_ORDEN_MS = 8_000L
        // 10 s de audio guardado: mientras Whisper piensa (1 a 2 s en un celular barato) no se pierde lo que sigue.
        private const val BUFER_BYTES = Oido.MUESTREO * 2 * 10
        private const val ACCION_APAGAR = "pe.secretariavip.app.APAGAR_ESCUCHA"

        @Volatile var encendido = false
            private set

        fun encender(c: Context) {
            c.getSharedPreferences("voz", Context.MODE_PRIVATE).edit().putBoolean("encendida", true).apply()
            ContextCompat.startForegroundService(c, Intent(c, EscuchaService::class.java))
        }

        fun apagar(c: Context) {
            c.getSharedPreferences("voz", Context.MODE_PRIVATE).edit().putBoolean("encendida", false).apply()
            c.stopService(Intent(c, EscuchaService::class.java))
        }

        /** La frase y el nombre los guarda la pantalla al leer /app/activacion. */
        fun guardarActivacion(c: Context, palabra: String, nombre: String) {
            c.getSharedPreferences("voz", Context.MODE_PRIVATE).edit()
                .putString("palabra", palabra).putString("nombre", nombre).apply()
        }

        fun palabraClave(c: Context): String =
            (c.getSharedPreferences("voz", Context.MODE_PRIVATE).getString("palabra", "secretaria") ?: "secretaria")
                .replaceFirstChar { it.uppercase() }

        fun frase(c: Context): String {
            val p = c.getSharedPreferences("voz", Context.MODE_PRIVATE)
            return "${p.getString("palabra", "secretaria")} ${p.getString("nombre", "")}".trim()
        }
    }

    @Volatile private var seguir = false
    @Volatile private var hablandoElla = false
    private var hilo: Thread? = null
    private var voz: TextToSpeech? = null
    private var vozLista = false

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        crearCanales()
        voz = TextToSpeech(this, this)
    }

    override fun onInit(estado: Int) {
        vozLista = estado == TextToSpeech.SUCCESS
        if (vozLista) voz?.language = Locale.forLanguageTag("es-PE")
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACCION_APAGAR) {
            apagar(this)
            return START_NOT_STICKY
        }
        val tienePermiso = ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) ==
            PackageManager.PERMISSION_GRANTED
        if (!tienePermiso || !Modelos.listos(this)) {
            stopSelf()
            return START_NOT_STICKY
        }
        val aviso = avisoFijo()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(AVISO_FIJO, aviso, ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)
        } else {
            startForeground(AVISO_FIJO, aviso)
        }
        if (!seguir) {
            seguir = true
            encendido = true
            hilo = thread(name = "oido-secretaria") { escuchar() }
        }
        // Si Android la mata por memoria, NO se vuelve a prender sola: desde segundo plano Android 14
        // ya no le da el micrófono. El cliente la prende otra vez abriendo la app.
        return START_NOT_STICKY
    }

    @SuppressLint("MissingPermission")   // se revisa en onStartCommand
    private fun escuchar() {
        val oido = try {
            Oido(this)
        } catch (e: Throwable) {
            Log.e(TAG, "No se pudieron cargar los modelos", e)
            avisar("No pude cargar mis oídos. Abra la app y vuelva a encender la escucha.")
            stopSelf()
            return
        }
        val minimo = AudioRecord.getMinBufferSize(Oido.MUESTREO, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val mic = AudioRecord(
            MediaRecorder.AudioSource.VOICE_RECOGNITION, Oido.MUESTREO,
            AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(minimo, BUFER_BYTES),
        )
        val tono = runCatching { ToneGenerator(AudioManager.STREAM_NOTIFICATION, 80) }.getOrNull()
        val crudo = ShortArray(1600)   // 0,1 s
        var esperandoOrdenHasta = 0L
        var despertador = Despertador("secretaria", "")
        var oreja: Oreja? = null       // Vosk (principal). null = Whisper de respaldo
        var claveDespertador = ""
        val recientes = ArrayDeque<Pair<Long, FloatArray>>()   // últimas frases (cuándo terminó, audio)
        var llamadaPendienteHasta = 0L // Vosk la oyó, falta que Silero cierre esa frase
        try {
            mic.startRecording()
            while (seguir) {
                val n = mic.read(crudo, 0, crudo.size)
                if (n <= 0) continue
                if (hablandoElla) {        // no oírse a sí misma
                    oido.olvidar()
                    continue
                }
                val clave = frase(this)            // si cambió el nombre en la app, se toma al toque
                if (clave != claveDespertador) {
                    val p = getSharedPreferences("voz", MODE_PRIVATE)
                    val palabra = p.getString("palabra", "secretaria") ?: "secretaria"
                    val nombre = p.getString("nombre", "") ?: ""
                    despertador = Despertador(palabra, nombre)
                    oreja?.cerrar()
                    oreja = runCatching { Oreja(this, palabra, nombre) }
                        .onFailure { Log.e(TAG, "Vosk no cargó", it) }.getOrNull()
                    Log.i(TAG, if (oreja != null) "Activación con Vosk" else "Activación con Whisper (respaldo)")
                    claveDespertador = clave
                }
                val ahora = SystemClock.elapsedRealtime()
                val muestras = FloatArray(n) { crudo[it] / 32768f }
                val o = oreja
                if (o == null) {
                    // RESPALDO: Whisper transcribe cada frase y se busca «secretaria + nombre» en el texto.
                    for (texto in oido.oir(muestras)) {
                        if (SystemClock.elapsedRealtime() < esperandoOrdenHasta) {
                            esperandoOrdenHasta = 0L
                            mandar(texto)
                            continue
                        }
                        val llamado = despertador.revisar(texto) ?: continue
                        esperandoOrdenHasta = atender(llamado.orden, tono)
                    }
                } else {
                    // PRINCIPAL: Vosk decide si oyó la frase; Whisper solo trabaja para la orden.
                    for (pedazo in oido.pedazos(muestras)) {
                        if (ahora < esperandoOrdenHasta) {         // la frase después del tono es la orden
                            esperandoOrdenHasta = 0L
                            mandar(oido.transcribir(pedazo))
                            continue
                        }
                        recientes.addLast(ahora to pedazo)
                        while (recientes.size > 3) recientes.removeFirst()
                    }
                    if (o.oyo(crudo, n)) llamadaPendienteHasta = ahora + 2_000
                    if (llamadaPendienteHasta != 0L && !oido.hablando()) {
                        // la frase donde la llamaron: la más reciente que terminó en los últimos 3 s
                        val frase = recientes.lastOrNull()?.takeIf { ahora - it.first < 3_000 }?.second
                        if (frase != null || ahora > llamadaPendienteHasta) {
                            llamadaPendienteHasta = 0L
                            recientes.clear()
                            val orden = frase?.let { despertador.ordenTrasLlamado(oido.transcribir(it)) } ?: ""
                            esperandoOrdenHasta = atender(orden, tono)
                        }
                    }
                }
                // Si después del tono no dijo nada en 8 s (y no está hablando), se vuelve a dormir.
                if (esperandoOrdenHasta != 0L && SystemClock.elapsedRealtime() > esperandoOrdenHasta && !oido.hablando()) {
                    esperandoOrdenHasta = 0L
                }
            }
        } catch (e: Throwable) {
            Log.e(TAG, "Se cayó la escucha", e)
        } finally {
            runCatching { mic.stop() }
            mic.release()
            tono?.release()
            oreja?.cerrar()
            oido.cerrar()
        }
    }

    /** La llamaron. Con orden en la misma frase, se manda; si no, tono y espera la siguiente (devuelve hasta cuándo). */
    private fun atender(orden: String, tono: ToneGenerator?): Long {
        if (orden.split(" ").count { it.isNotBlank() } >= 2) {
            mandar(orden)
            return 0L
        }
        tono?.startTone(ToneGenerator.TONE_PROP_ACK, 200)
        return SystemClock.elapsedRealtime() + ESPERA_ORDEN_MS
    }

    /** La orden (ya en texto) va al servidor, que la entiende igual que una nota de voz de WhatsApp. */
    private fun mandar(orden: String) = thread {
        val llave = Cofre(this).leer(Cofre.LLAVE)
        if (llave == null) {
            avisar("Entre otra vez a la app con su celular para que pueda recibir sus órdenes.")
            return@thread
        }
        val r = runCatching { Servidor.post("/app/orden", JSONObject().put("texto", orden), llave) }
        r.onSuccess {
            val texto = it.optString("respuesta")
            avisar(texto.ifBlank { "Listo." })
            decir(it.optString("voz").ifBlank { texto })
        }
        r.onFailure { e ->
            val msj = if (e is Servidor.Error && e.codigo == 401) "Entre otra vez a la app con su celular."
            else "No pude enviar su orden (sin internet). Dígamela otra vez en un momento: «$orden»"
            avisar(msj)
            decir("No pude enviar su orden. Revise su internet.")
        }
    }

    private fun decir(texto: String) {
        if (!vozLista || texto.isBlank()) return
        hablandoElla = true
        val limpio = texto.replace(Regex("[•✅❌📝❗📋🗑️🌴]"), "").take(TextToSpeech.getMaxSpeechInputLength() - 1)
        voz?.setOnUtteranceProgressListener(object : android.speech.tts.UtteranceProgressListener() {
            override fun onStart(id: String?) {}
            override fun onDone(id: String?) { hablandoElla = false }
            @Deprecated("Android lo pide") override fun onError(id: String?) { hablandoElla = false }
        })
        voz?.speak(limpio, TextToSpeech.QUEUE_FLUSH, null, "respuesta")
    }

    private fun crearCanales() {
        val nm = getSystemService(NotificationManager::class.java) ?: return
        nm.createNotificationChannel(
            NotificationChannel(CANAL, "Escucha de su secretaria", NotificationManager.IMPORTANCE_LOW)
                .apply { description = "Aviso fijo mientras su secretaria espera que la llame por su nombre" })
        nm.createNotificationChannel(
            NotificationChannel(CANAL_RESPUESTA, "Respuestas de su secretaria", NotificationManager.IMPORTANCE_DEFAULT))
    }

    private fun abrirApp(): PendingIntent = PendingIntent.getActivity(
        this, 0, Intent(this, InicioActivity::class.java), PendingIntent.FLAG_IMMUTABLE)

    private fun avisoFijo(): Notification {
        val apagar = PendingIntent.getService(
            this, 1, Intent(this, EscuchaService::class.java).setAction(ACCION_APAGAR), PendingIntent.FLAG_IMMUTABLE)
        return NotificationCompat.Builder(this, CANAL)
            .setSmallIcon(R.drawable.ic_secretaria)
            .setContentTitle("Secretaria escuchando")
            .setContentText("Diga «${palabraClave(this)}» y su orden. El audio no sale del celular.")
            .setOngoing(true)
            .setContentIntent(abrirApp())
            .addAction(0, "Apagar", apagar)
            .build()
    }

    private fun avisar(texto: String) {
        val n = NotificationCompat.Builder(this, CANAL_RESPUESTA)
            .setSmallIcon(R.drawable.ic_secretaria)
            .setContentTitle("Su secretaria")
            .setContentText(texto)
            .setStyle(NotificationCompat.BigTextStyle().bigText(texto))
            .setContentIntent(abrirApp())
            .setAutoCancel(true)
            .build()
        runCatching { getSystemService(NotificationManager::class.java)?.notify(AVISO_RESPUESTA, n) }
    }

    override fun onDestroy() {
        seguir = false
        encendido = false
        hilo?.join(1_000)
        voz?.shutdown()
        super.onDestroy()
    }
}
