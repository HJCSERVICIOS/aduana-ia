package pe.secretariavip.app

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Typeface
import android.net.ConnectivityManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.text.InputType
import android.widget.EditText
import android.view.WindowManager
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import org.json.JSONObject
import pe.secretariavip.app.voz.EscuchaService
import pe.secretariavip.app.voz.Modelos
import kotlin.concurrent.thread

/**
 * Pantalla principal (esqueleto). Aquí irán: resumen del día, recados, agenda, «Darle órdenes»,
 * activar el desvío de llamadas, pagar con Yape y recomendar (docs/seguridad-apk.md, sección 9).
 */
class InicioActivity : AppCompatActivity() {
    private lateinit var cofre: Cofre
    private lateinit var saludo: TextView
    private lateinit var vozEstado: TextView
    private lateinit var vozBoton: Button
    private lateinit var desafiliar: Button
    private var devuelve = false    // está en sus 7 días: se le devuelve su mes

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // FLAG_SECURE: sin capturas de pantalla ni vista previa en «apps recientes» (datos de pacientes)
        window.setFlags(WindowManager.LayoutParams.FLAG_SECURE, WindowManager.LayoutParams.FLAG_SECURE)
        cofre = Cofre(this)
        val p = (24 * resources.displayMetrics.density).toInt()
        val raiz = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(p, p * 2, p, p) }
        saludo = TextView(this).apply { text = "Cargando…"; textSize = 22f }
        raiz.addView(saludo)
        // Activación por voz: «Secretaria Laura, …» (sherpa-onnx + Whisper dentro del celular)
        vozEstado = TextView(this).apply { textSize = 17f; setPadding(0, p, 0, p / 3) }
        vozBoton = Button(this).apply { setOnClickListener { alternarEscucha() } }
        raiz.addView(vozEstado)
        raiz.addView(vozBoton)
        fun titulo(t: String) = raiz.addView(TextView(this).apply {
            text = t; textSize = 19f; setTypeface(typeface, Typeface.BOLD); setPadding(0, p, 0, p / 4)
        })
        titulo("Ajustes")
        raiz.addView(Button(this).apply { text = "Cambiar el nombre de mi secretaria"; setOnClickListener { pedirNombre(false) } })
        raiz.addView(Button(this).apply { text = "Buscar actualización"; setOnClickListener { actualizar(true) } })
        raiz.addView(Button(this).apply { text = "Salir de este celular"; setOnClickListener { salir() } })
        desafiliar = Button(this).apply { text = "Desafiliarme"; isEnabled = false }
        raiz.addView(desafiliar)
        raiz.addView(Button(this).apply { text = "Mis celulares conectados"; setOnClickListener { verSesiones() } })
        raiz.addView(Button(this).apply { text = "Borrar mi cuenta"; setOnClickListener { confirmarBorrado() } })
        titulo("Legal")
        raiz.addView(Button(this).apply { text = "Ver cómo funciona"; setOnClickListener { Legal.abrir(this@InicioActivity, "demo") } })
        Legal.DOCUMENTOS.forEach { (nombre, ruta) ->
            raiz.addView(Button(this).apply { text = nombre; setOnClickListener { Legal.abrir(this@InicioActivity, ruta) } })
        }
        setContentView(ScrollView(this).apply { addView(raiz) })
        cargar()
        actualizar(false)
    }

    override fun onResume() {
        super.onResume()
        pintarVoz()
    }

    private fun llave() = cofre.leer(Cofre.LLAVE)

    // ── Activación por voz ────────────────────────────────────────────────────────────────────────────────
    private fun pintarVoz() {
        val clave = EscuchaService.palabraClave(this)
        if (EscuchaService.encendido) {
            vozEstado.text = "🎙️ Le escucho. Diga «$clave» y su orden. Por ejemplo: «$clave, ¿quién me llamó hoy?»"
            vozBoton.text = "Apagar la escucha"
        } else {
            vozEstado.text = "Llámeme por mi nombre, sin tocar el celular."
            vozBoton.text = "Encender la escucha"
        }
    }

    private fun alternarEscucha() {
        if (EscuchaService.encendido) {
            EscuchaService.apagar(this)
            vozBoton.postDelayed({ pintarVoz() }, 300)
            return
        }
        val faltan = mutableListOf(Manifest.permission.RECORD_AUDIO)
        if (Build.VERSION.SDK_INT >= 33) faltan += Manifest.permission.POST_NOTIFICATIONS
        val pedir = faltan.filter { ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED }
        if (pedir.isNotEmpty()) {
            if (Manifest.permission.RECORD_AUDIO in pedir) {
                aviso("Necesito el micrófono", "Para oír cuando me llame por mi nombre. Lo que usted dice se " +
                    "entiende DENTRO de su celular; a la oficina solo llega el texto de sus órdenes.")
            }
            requestPermissions(pedir.toTypedArray(), PEDIR_MICROFONO)
            return
        }
        prepararYEncender()
    }

    override fun onRequestPermissionsResult(codigo: Int, permisos: Array<out String>, resultados: IntArray) {
        super.onRequestPermissionsResult(codigo, permisos, resultados)
        if (codigo != PEDIR_MICROFONO) return
        val mic = permisos.indexOf(Manifest.permission.RECORD_AUDIO)
        if (mic >= 0 && resultados.getOrNull(mic) == PackageManager.PERMISSION_GRANTED) prepararYEncender()
        else aviso("Sin micrófono", "Sin ese permiso no puedo oír cuando me llama. Puede darlo después en Ajustes.")
    }

    /** Lee nombre y modelos del servidor; si falta el nombre lo pide; baja los modelos (una vez) y enciende. */
    private fun prepararYEncender(conDatosMoviles: Boolean = false): Thread = thread {
        val r = runCatching { Servidor.get("/app/activacion", llave()) }
        runOnUiThread {
            val a = r.getOrElse { e ->
                if (e is Servidor.Error && e.codigo == 401) volverAEntrar() else aviso("Sin conexión", "Intente de nuevo.")
                return@runOnUiThread
            }
            EscuchaService.guardarActivacion(this, a.optString("palabra", "secretaria"), a.optString("nombre"))
            val lista = Modelos.leerLista(a.optJSONArray("modelos") ?: org.json.JSONArray())
            val faltan = Modelos.faltan(this, lista)
            val datosMoviles = getSystemService(ConnectivityManager::class.java)?.isActiveNetworkMetered ?: true
            if (faltan > 0 && datosMoviles && !conDatosMoviles) {
                AlertDialog.Builder(this)
                    .setTitle("Una sola descarga")
                    .setMessage("Para entenderle sin internet necesito bajar ${faltan / 1_000_000} MB una sola vez. " +
                        "Mejor con wifi. ¿Lo bajo ahora con sus datos?")
                    .setPositiveButton("Sí, ahora") { _, _ -> prepararYEncender(true) }
                    .setNegativeButton("Espero el wifi", null)
                    .show()
                return@runOnUiThread
            }
            bajarYEncender(lista)
        }
    }

    private fun bajarYEncender(lista: List<Modelos.Archivo>) = thread {
        val r = runCatching {
            Modelos.asegurar(this, lista) { hecho, total ->
                if (total > 0) runOnUiThread { vozEstado.text = "Preparando mis oídos… ${hecho * 100 / total} %" }
            }
        }
        runOnUiThread {
            r.onSuccess {
                EscuchaService.encender(this)
                vozBoton.postDelayed({ pintarVoz() }, 500)
            }
            r.onFailure { e ->
                pintarVoz()
                aviso("No se pudo preparar", e.message ?: "Intente de nuevo con wifi.")
            }
        }
    }

    private fun pedirNombre(luegoEncender: Boolean) {
        val campo = EditText(this).apply { hint = "Laura"; inputType = InputType.TYPE_TEXT_FLAG_CAP_WORDS }
        AlertDialog.Builder(this)
            .setTitle("¿Qué nombre le pone a su secretaria?")
            .setMessage("Así me presento. Para darme órdenes basta decir «Secretaria», con o sin mi nombre.")
            .setView(campo)
            .setPositiveButton("Guardar") { _, _ ->
                val nombre = campo.text.toString().trim()
                thread {
                    val r = runCatching { Servidor.post("/app/nombre-asistente", JSONObject().put("nombre", nombre), llave()) }
                    runOnUiThread {
                        r.onSuccess {
                            EscuchaService.guardarActivacion(this, it.optString("palabra", "secretaria"), it.optString("nombre"))
                            pintarVoz()
                            if (luegoEncender) prepararYEncender() else aviso("Listo", it.optString("respuesta"))
                        }
                        r.onFailure { e -> aviso("No se guardó", e.message ?: "Intente de nuevo.") }
                    }
                }
            }
            .setNegativeButton("Cancelar", null)
            .show()
    }

    private fun cargar() = thread {
        val r = runCatching { Servidor.get("/app/yo", llave()) }
        runOnUiThread {
            r.onSuccess {
                val estado = it.optJSONObject("estado") ?: JSONObject()
                saludo.text = "Hola, ${it.optString("nombre")}\n${estado.optString("texto")}"
                val yaSeFue = estado.optString("fase") in listOf("desafiliado", "se_va", "por_pagar")
                desafiliar.isEnabled = true
                desafiliar.visibility = if (yaSeFue) android.view.View.GONE else android.view.View.VISIBLE
                desafiliar.setOnClickListener { preguntarDesafiliar(estado.optString("si_se_va")) }
                devuelve = estado.optString("fase") in listOf("garantia", "por_activar")
            }
            r.onFailure { e ->
                if (e is Servidor.Error && e.codigo == 401) volverAEntrar()
                else saludo.text = "Sin conexión. Intente de nuevo."
            }
        }
    }

    // ── Desafiliarse: dentro de los 7 días de prueba se le devuelve su mes, no la activación asistida (las reglas las pone el servidor) ──
    private fun preguntarDesafiliar(quePasa: String) {
        val motivo = EditText(this).apply { hint = "¿Por qué se va? (opcional)"; inputType = InputType.TYPE_TEXT_FLAG_CAP_SENTENCES or InputType.TYPE_CLASS_TEXT }
        AlertDialog.Builder(this)
            .setTitle("¿Desea desafiliarse?")
            .setMessage(quePasa)
            .setView(motivo)
            .setPositiveButton("Sí, desafiliarme") { _, _ -> desafiliarse(motivo.text.toString()) }
            .setNegativeButton("Me quedo", null)
            .show()
    }

    private fun desafiliarse(motivo: String) = thread {
        val r = runCatching { Servidor.post("/app/desafiliar", JSONObject().put("confirmo", true).put("motivo", motivo), llave()) }
        runOnUiThread {
            r.onFailure { e ->
                if (e is Servidor.Error && e.codigo == 401) volverAEntrar()
                else aviso("No se pudo", e.message ?: "Sin conexión. Intente de nuevo.")
            }
            r.onSuccess {
                cargar()
                val apagada = it.optString("hasta").isBlank()
                if (apagada) EscuchaService.apagar(this)
                AlertDialog.Builder(this).setTitle("Listo").setMessage(it.optString("texto"))
                    .setPositiveButton("Entendido", null)
                    // Solo abre el marcador con ##004# escrito: la llamada la hace él.
                    .apply { if (apagada) setNeutralButton("Quitar el desvío") { _, _ -> quitarDesvio() } }
                    .show()
            }
        }
    }

    private fun quitarDesvio() {
        runCatching { startActivity(Intent(Intent.ACTION_DIAL, Uri.fromParts("tel", "##004#", null))) }
            .onFailure { aviso("Márquelo a mano", "Marque ##004# y llame.") }
    }

    private fun actualizar(avisarSiAlDia: Boolean) = thread {
        val r = runCatching { Actualizador.buscar(this) }
        runOnUiThread {
            when (val b = r.getOrNull()) {
                is Actualizador.Busqueda.Lista -> preguntar(b)
                is Actualizador.Busqueda.Rechazada -> aviso("Actualización bloqueada", b.motivo)
                is Actualizador.Busqueda.AlDia -> if (avisarSiAlDia) aviso("Todo al día", "Ya tiene la última versión.")
                null -> if (avisarSiAlDia) aviso("Sin conexión", "No se pudo revisar. Intente más tarde.")
            }
        }
    }

    private fun preguntar(b: Actualizador.Busqueda.Lista) {
        AlertDialog.Builder(this)
            .setTitle("Nueva versión ${b.v.nombre}")
            .setMessage(b.v.notas.ifBlank { "Mejoras y correcciones." })
            .setCancelable(!b.v.obligatoria)
            .setPositiveButton("Actualizar") { _, _ ->
                if (!Actualizador.puedeInstalar(this)) {
                    aviso("Un permiso más", "Active «Permitir de esta fuente» y vuelva con la flecha de atrás.")
                    Actualizador.pedirPermiso(this)
                } else Actualizador.instalar(this, b.apk)
            }
            .apply { if (!b.v.obligatoria) setNegativeButton("Después", null) }
            .show()
    }

    private fun aviso(titulo: String, texto: String) =
        AlertDialog.Builder(this).setTitle(titulo).setMessage(texto).setPositiveButton("OK", null).show()

    private fun salir() = thread {
        runCatching { Servidor.post("/app/salir", JSONObject(), llave()) }
        runOnUiThread { volverAEntrar() }
    }

    /** En qué celulares está abierta la cuenta, y un botón para cerrarla en todos (celular perdido). */
    private fun verSesiones() = thread {
        val r = runCatching { Servidor.get("/app/sesiones", llave()).getJSONArray("sesiones") }
        runOnUiThread {
            r.onFailure { aviso("Sin conexión", it.message ?: "Intente de nuevo.") }
            r.onSuccess { lista ->
                val texto = (0 until lista.length()).map { lista.getJSONObject(it) }.joinToString("\n") {
                    "• ${it.optString("equipo")}" + if (it.optBoolean("esta")) " (este)" else ""
                }
                AlertDialog.Builder(this)
                    .setTitle("Celulares conectados")
                    .setMessage("$texto\n\nSi no reconoce alguno, cierre todos. Para volver a entrar se pide un código.")
                    .setPositiveButton("Cerrar en todos") { _, _ -> pedirYSalir("/app/salir-de-todo", "No se pudieron cerrar") }
                    .setNegativeButton("Está bien", null)
                    .show()
            }
        }
    }

    private fun confirmarBorrado() {
        AlertDialog.Builder(this)
            .setTitle("¿Borrar su cuenta?")
            .setMessage("Se borran sus datos, recados, citas y mensajes de voz, y su secretaria deja de contestar. " +
                (if (devuelve) "Le devolvemos su mes por Yape; la activación asistida no se devuelve. " else "Pierde los días que le queden pagados. ") +
                "No se puede deshacer.")
            .setPositiveButton("Sí, borrar todo") { _, _ -> pedirYSalir("/app/borrar-cuenta", "No se pudo borrar") }
            .setNegativeButton("No", null)
            .show()
    }

    /** Solo sale de la app si el servidor confirmó: nunca dice «borrado» si no fue verdad. */
    private fun pedirYSalir(ruta: String, siFalla: String) = thread {
        val r = runCatching { Servidor.post(ruta, JSONObject(), llave()) }
        runOnUiThread {
            r.onSuccess { volverAEntrar() }
            r.onFailure { aviso(siFalla, it.message ?: "Intente de nuevo.") }
        }
    }

    private fun volverAEntrar() {
        EscuchaService.apagar(this)
        cofre.borrar(Cofre.LLAVE)
        startActivity(Intent(this, EntrarActivity::class.java))
        finish()
    }

    companion object {
        private const val PEDIR_MICROFONO = 41
    }
}
