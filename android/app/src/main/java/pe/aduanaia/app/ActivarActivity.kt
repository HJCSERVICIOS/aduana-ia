package pe.aduanaia.app

import android.os.Bundle
import android.view.View
import android.widget.Button
import android.widget.CheckBox
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.google.android.material.textfield.TextInputEditText
import kotlin.concurrent.thread

/** El cliente ya pagó: escribe su celular y el código que le llegó por WhatsApp. */
class ActivarActivity : AppCompatActivity() {

    private lateinit var ajustes: Ajustes

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_activar)
        ajustes = Ajustes(this)
        val casilla = findViewById<CheckBox>(R.id.aceptoLegal)
        Legal.enlazar(findViewById(R.id.textoLegal), casilla)
        casilla.setOnCheckedChangeListener { _, marcada -> findViewById<Button>(R.id.btnActivar).isEnabled = marcada }
        findViewById<Button>(R.id.btnActivar).setOnClickListener { activar() }
        findViewById<Button>(R.id.btnVolver).setOnClickListener { finish() }
    }

    private fun texto(id: Int) = findViewById<TextInputEditText>(id).text.toString().trim()

    private fun activar() {
        val celular = texto(R.id.celular)
        val codigo = texto(R.id.codigo)
        if (Filtro.normalizar(celular).length != 9 || codigo.count { it.isLetterOrDigit() } != 8) {
            mensaje("Escribe tu celular de 9 números y el código de 8 letras y números.")
            return
        }
        val boton = findViewById<Button>(R.id.btnActivar)
        boton.isEnabled = false
        mensaje("")
        thread {
            val r = runCatching { Central(ajustes).activar(celular, codigo) }
            runOnUiThread {
                if (isDestroyed) return@runOnUiThread
                boton.isEnabled = true
                r.onSuccess { listo(it) }.onFailure { mensaje(it.message ?: "Algo falló. Inténtalo otra vez.") }
            }
        }
    }

    private fun listo(e: EstadoPlan) {
        ajustes.legalAceptado = Legal.VERSION
        MaterialAlertDialogBuilder(this)
            .setTitle("Aduana está activada")
            .setMessage(Planes.resumen(e) + "\n\nAhora activa el filtro y el desvío en la pantalla principal.")
            .setCancelable(false)
            .setPositiveButton("Continuar") { _, _ -> finish() }
            .show()
    }

    private fun mensaje(texto: String) {
        findViewById<TextView>(R.id.mensaje).apply {
            text = texto
            visibility = if (texto.isEmpty()) View.GONE else View.VISIBLE
        }
    }
}
