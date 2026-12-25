package pe.aduanaia.app

import android.app.Activity
import android.content.Intent
import android.provider.ContactsContract.CommonDataKinds.Phone
import android.view.View
import android.widget.Button
import android.widget.CheckBox
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import org.json.JSONObject
import kotlin.concurrent.thread

/**
 * Bromas a contactos. Regla: sin aceptar la responsabilidad (por la broma y por los
 * datos de esa persona) no se trolea a ningún contacto. La aceptación es por persona,
 * se guarda en el servidor y recién entonces la llamada de ese contacto va a la Aduana.
 *
 * Crear en onCreate de la pantalla (registra el selector de contactos).
 */
class Bromas(private val pantalla: AppCompatActivity, private val ajustes: Ajustes) {

    private val elegir = pantalla.registerForActivityResult(ActivityResultContracts.StartActivityForResult()) {
        val uri = it.data?.data
        if (it.resultCode != Activity.RESULT_OK || uri == null) return@registerForActivityResult
        pantalla.contentResolver.query(uri, arrayOf(Phone.NUMBER, Phone.DISPLAY_NAME), null, null, null)?.use { c ->
            if (c.moveToFirst()) pedirAceptacion(Filtro.normalizar(c.getString(0)), c.getString(1).orEmpty())
        }
    }

    init {
        pantalla.findViewById<Button>(R.id.btnElegirBroma).setOnClickListener {
            if (!Servidor.configurado(ajustes) || ajustes.numeroAduana.isBlank()) {
                aviso("Primero completa el número de la Aduana y los datos del servidor, y guarda.")
            } else {
                elegir.launch(Intent(Intent.ACTION_PICK, Phone.CONTENT_URI))
            }
        }
        pantalla.findViewById<Button>(R.id.btnQuitarBroma).setOnClickListener { elegirCualQuitar() }
        mostrar()
        reintentarQuitar()
    }

    private fun pedirAceptacion(numero: String, nombre: String) {
        if (numero.length < 6 || Filtro.esEmergencia(numero)) {
            aviso("A ese número no se le pueden hacer bromas.")
            return
        }
        val vista = pantalla.layoutInflater.inflate(R.layout.dialogo_broma, null)
        val casilla = vista.findViewById<CheckBox>(R.id.casillaAcepto)
        val dialogo = AlertDialog.Builder(pantalla)
            .setTitle("Broma a ${nombre.ifBlank { numero }}")
            .setView(vista)
            .setNegativeButton("Cancelar", null)
            .setPositiveButton(R.string.broma_boton) { _, _ -> if (casilla.isChecked) aceptar(numero, nombre) }
            .create()
        dialogo.show()
        // El botón está apagado hasta que marque la casilla; nunca viene marcada.
        val boton = dialogo.getButton(AlertDialog.BUTTON_POSITIVE)
        boton.isEnabled = casilla.isChecked
        casilla.setOnCheckedChangeListener { _, marcada -> boton.isEnabled = marcada }
    }

    private fun aceptar(numero: String, nombre: String) {
        val cuerpo = JSONObject().put("numero", numero).put("acepto", true)
            .put("version", pantalla.getString(R.string.broma_version))
        thread {
            val codigo = Servidor.enviar(ajustes, "/bromas/aceptar", cuerpo)
            pantalla.runOnUiThread {
                if (codigo in 200..299) {
                    ajustes.agregarBroma(numero, nombre)
                    mostrar()
                    aviso("Listo. Cuando esa persona te llame, le contesta la Aduana.")
                } else {
                    aviso(
                        when (codigo) {
                            403 -> "Elegir a quién hacerle una broma es del plan Full."
                            409 -> "El texto de aceptación cambió. Actualiza la app y acepta de nuevo."
                            -1 -> "Sin conexión con el servidor: la broma no se activó."
                            else -> "El servidor respondió $codigo: la broma no se activó."
                        }
                    )
                }
            }
        }
    }

    private fun elegirCualQuitar() {
        val lista = ajustes.bromas.toList()
        if (lista.isEmpty()) {
            aviso("No tienes bromas activas.")
            return
        }
        AlertDialog.Builder(pantalla)
            .setTitle("¿A quién le quitas la broma?")
            .setItems(lista.map { (n, nombre) -> nombre.ifBlank { n } }.toTypedArray()) { _, i ->
                ajustes.quitarBroma(lista[i].first) // desde ya su llamada suena normal
                mostrar()
                reintentarQuitar()
            }
            .setNegativeButton("Cancelar", null)
            .show()
    }

    /** Le cuenta al servidor las bromas quitadas; si no hay conexión, se reintenta al abrir la app. */
    private fun reintentarQuitar() {
        val pendientes = ajustes.bromasPorQuitar
        if (pendientes.isEmpty() || !Servidor.configurado(ajustes)) return
        thread {
            val hechas = pendientes.filter {
                Servidor.enviar(ajustes, "/bromas/quitar", JSONObject().put("numero", it)) in 200..299
            }
            pantalla.runOnUiThread {
                ajustes.confirmarQuitadas(hechas.toSet())
                aviso(
                    if (hechas.size == pendientes.size) "Broma quitada."
                    else "Sin conexión con el servidor. Vuelve a abrir la app para terminar de quitar la broma."
                )
            }
        }
    }

    private fun mostrar() {
        val bromas = ajustes.bromas
        pantalla.findViewById<TextView>(R.id.listaBromas).text =
            if (bromas.isEmpty()) "No hay bromas activas: todos tus contactos suenan normal."
            else bromas.entries.joinToString("\n") { (n, nombre) -> "😂 ${nombre.ifBlank { n }} · aceptaste la responsabilidad" }
        pantalla.findViewById<Button>(R.id.btnQuitarBroma).visibility = if (bromas.isEmpty()) View.GONE else View.VISIBLE
    }

    private fun aviso(msg: String) = Toast.makeText(pantalla, msg, Toast.LENGTH_LONG).show()
}
