package pe.secretariavip.app

import android.content.Intent
import android.os.Bundle
import android.view.WindowManager
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import org.json.JSONObject
import kotlin.concurrent.thread

/**
 * Pantalla principal (esqueleto). Aquí irán: resumen del día, recados, agenda, «Darle órdenes»,
 * activar el desvío de llamadas, pagar con Yape y recomendar (docs/seguridad-apk.md, sección 9).
 */
class InicioActivity : AppCompatActivity() {
    private lateinit var cofre: Cofre
    private lateinit var saludo: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // FLAG_SECURE: sin capturas de pantalla ni vista previa en «apps recientes» (datos de pacientes)
        window.setFlags(WindowManager.LayoutParams.FLAG_SECURE, WindowManager.LayoutParams.FLAG_SECURE)
        cofre = Cofre(this)
        val p = (24 * resources.displayMetrics.density).toInt()
        val raiz = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(p, p * 2, p, p) }
        saludo = TextView(this).apply { text = "Cargando…"; textSize = 22f }
        raiz.addView(saludo)
        raiz.addView(Button(this).apply { text = "Buscar actualización"; setOnClickListener { actualizar(true) } })
        raiz.addView(Button(this).apply { text = "Salir de este celular"; setOnClickListener { salir() } })
        setContentView(raiz)
        cargar()
        actualizar(false)
    }

    private fun llave() = cofre.leer(Cofre.LLAVE)

    private fun cargar() = thread {
        val r = runCatching { Servidor.get("/app/yo", llave()) }
        runOnUiThread {
            r.onSuccess { saludo.text = "Hola, ${it.optString("nombre")}\nPlan: ${it.optString("plan")}" }
            r.onFailure { e ->
                if (e is Servidor.Error && e.codigo == 401) volverAEntrar()
                else saludo.text = "Sin conexión. Intente de nuevo."
            }
        }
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

    private fun volverAEntrar() {
        cofre.borrar(Cofre.LLAVE)
        startActivity(Intent(this, EntrarActivity::class.java))
        finish()
    }
}
