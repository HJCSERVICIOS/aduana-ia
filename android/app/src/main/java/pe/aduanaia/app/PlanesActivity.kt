package pe.aduanaia.app

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.widget.Button
import android.widget.CheckBox
import android.widget.LinearLayout
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import com.google.android.material.card.MaterialCardView
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import kotlin.concurrent.thread

/** El cliente elige su plan. Los pagados quedan «por pagar»: el cobro todavía no está en la app. */
class PlanesActivity : AppCompatActivity() {

    private lateinit var ajustes: Ajustes
    private lateinit var central: Central
    private var estado: EstadoPlan? = null
    private var elegido = ""
    private var enviando = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_planes)
        ajustes = Ajustes(this)
        central = Central(ajustes)
        estado = ajustes.plan()
        elegido = savedInstanceState?.getString("elegido")
            ?: estado?.pendiente?.ifEmpty { null }
            ?: estado?.plan?.ifEmpty { null }
            ?: Planes.TODOS.first { it.recomendado }.clave

        findViewById<CheckBox>(R.id.aceptoReglas).setOnCheckedChangeListener { _, _ -> pintarBoton() }
        Legal.enlazar(findViewById(R.id.textoLegal), findViewById(R.id.aceptoLegal))
        findViewById<CheckBox>(R.id.aceptoLegal).setOnCheckedChangeListener { _, _ -> pintarBoton() }
        findViewById<Button>(R.id.btnElegir).setOnClickListener { elegir() }
        findViewById<Button>(R.id.btnDesafiliar).setOnClickListener { preguntarDesafiliar() }
        findViewById<Button>(R.id.btnVolver).setOnClickListener { finish() }
        pintar()

        if (central.conectada) conCentral({ central.plan() })
        else mensaje("Para elegir, primero conecta la app con la central (dirección y token, en la pantalla principal).")
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString("elegido", elegido)
    }

    private fun elegir() {
        val plan = Planes.buscar(elegido) ?: return
        enviando = true
        pintarBoton()
        conCentral({ central.elegir(plan.clave) })
    }

    private fun preguntarDesafiliar() {
        val e = estado ?: return
        MaterialAlertDialogBuilder(this)
            .setTitle("¿Desafiliarte de Aduana?")
            .setMessage(Planes.avisoDesafiliar(e))
            .setNegativeButton("Me quedo", null)
            .setPositiveButton("Desafiliarme") { _, _ ->
                findViewById<Button>(R.id.btnDesafiliar).isEnabled = false
                conCentral({ central.desafiliar() }) { if (it.plan.isEmpty()) despedir() }
            }
            .show()
    }

    /** Ya no hay quien conteste: las llamadas vuelven a sonar y se quita el desvío de la operadora. */
    private fun despedir() {
        ajustes.numeroAduana = ""
        MaterialAlertDialogBuilder(this)
            .setTitle("Falta un paso: quita los desvíos")
            .setMessage("Se abre el marcador con el código listo. Presiona llamar, así tus llamadas dejan de ir a la Aduana.")
            .setCancelable(false)
            .setPositiveButton("Quitar los desvíos") { _, _ ->
                startActivity(Intent(Intent.ACTION_DIAL, Uri.parse("tel:" + Uri.encode(Filtro.CODIGO_QUITAR_DESVIOS))))
            }
            .show()
    }

    private fun conCentral(pedido: () -> EstadoPlan, alLograr: (EstadoPlan) -> Unit = {}) {
        thread {
            val resultado = runCatching(pedido)
            runOnUiThread {
                if (isDestroyed) return@runOnUiThread
                enviando = false
                resultado.onSuccess { estado = it; mensaje(""); alLograr(it) }
                    .onFailure { mensaje(it.message ?: "Algo falló. Inténtalo otra vez.") }
                pintar()
            }
        }
    }

    private fun pintar() {
        findViewById<TextView>(R.id.estadoPlan).text = Planes.resumen(estado)
        val lista = findViewById<LinearLayout>(R.id.listaPlanes)
        lista.removeAllViews()
        for (plan in Planes.visibles(estado)) {
            val vista = LayoutInflater.from(this).inflate(R.layout.item_plan, lista, false) as MaterialCardView
            vista.findViewById<TextView>(R.id.nombre).text = plan.nombre
            vista.findViewById<TextView>(R.id.precio).text = Planes.precio(plan)
            vista.findViewById<TextView>(R.id.incluye).text = plan.incluye.joinToString("\n") { "✓ $it" }
            val etiqueta = when {
                plan.clave == estado?.plan -> "Tu plan"
                plan.clave == estado?.pendiente -> "Por pagar"
                plan.recomendado -> "Recomendado"
                else -> ""
            }
            vista.findViewById<TextView>(R.id.etiqueta).apply {
                text = etiqueta
                visibility = if (etiqueta.isEmpty()) View.GONE else View.VISIBLE
            }
            vista.isChecked = plan.clave == elegido
            vista.strokeWidth = ((if (vista.isChecked) 3 else 1) * resources.displayMetrics.density).toInt()
            vista.setOnClickListener { elegido = plan.clave; pintar() }
            lista.addView(vista)
        }
        findViewById<Button>(R.id.btnDesafiliar).apply {
            visibility = if (Planes.puedeDesafiliarse(estado)) View.VISIBLE else View.GONE
            isEnabled = true
        }
        pintarBoton()
    }

    private fun pintarBoton() {
        val plan = Planes.buscar(elegido)
        val acepta = findViewById<CheckBox>(R.id.aceptoReglas).isChecked &&
            findViewById<CheckBox>(R.id.aceptoLegal).isChecked
        findViewById<Button>(R.id.btnElegir).apply {
            text = if (enviando) "Enviando…" else Planes.textoBoton(plan, estado)
            isEnabled = !enviando && central.conectada && Planes.puedeElegir(plan, estado, acepta)
        }
    }

    private fun mensaje(texto: String) {
        findViewById<TextView>(R.id.mensaje).apply {
            text = texto
            visibility = if (texto.isEmpty()) View.GONE else View.VISIBLE
        }
    }
}
