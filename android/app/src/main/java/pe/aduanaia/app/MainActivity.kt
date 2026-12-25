package pe.aduanaia.app

import android.Manifest
import android.app.role.RoleManager
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.RadioGroup
import android.widget.Spinner
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import com.google.android.material.materialswitch.MaterialSwitch
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

class MainActivity : AppCompatActivity() {

    private lateinit var ajustes: Ajustes

    private val personajes = listOf(
        "teofilo" to "Don Teófilo (jubilado medio sordo)",
        "chela" to "La tía Chela (chismosa)",
        "compadre" to "El Compadre Vendedor",
        "confundida" to "La señora confundida (cree que es Jorgito)",
    )

    private val pedirRol = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) {
        refrescarEstado()
    }
    private val pedirContactos = registerForActivityResult(ActivityResultContracts.RequestPermission()) {
        refrescarEstado()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        ajustes = Ajustes(this)

        findViewById<Button>(R.id.btnPlan).setOnClickListener {
            startActivity(Intent(this, PlanesActivity::class.java))
        }
        findViewById<Button>(R.id.btnActivar).setOnClickListener {
            startActivity(Intent(this, ActivarActivity::class.java))
        }
        // La app no crea cuentas: activar el filtro es el registro, y ahí se aceptan los términos.
        val casilla = findViewById<CheckBox>(R.id.aceptoLegal)
        Legal.enlazar(findViewById(R.id.textoLegal), casilla)
        casilla.isSaveEnabled = false   // manda lo guardado en Ajustes
        casilla.isChecked = ajustes.legalAceptado == Legal.VERSION
        casilla.setOnCheckedChangeListener { _, marcada ->
            ajustes.legalAceptado = if (marcada) Legal.VERSION else ""
            pedirLegal()
        }
        pedirLegal()
        findViewById<TextView>(R.id.verTerminos).setOnClickListener { Legal.abrir(this, Legal.TERMINOS) }
        findViewById<TextView>(R.id.verPrivacidad).setOnClickListener { Legal.abrir(this, Legal.PRIVACIDAD) }

        findViewById<Button>(R.id.btnRol).setOnClickListener { solicitarRol() }
        findViewById<Button>(R.id.btnContactos).setOnClickListener {
            pedirContactos.launch(Manifest.permission.READ_CONTACTS)
        }
        findViewById<Button>(R.id.btnDesvioOcupado).setOnClickListener { marcarDesvio(Filtro::codigoDesvioOcupado) }
        findViewById<Button>(R.id.btnDesvioNoContesta).setOnClickListener { marcarDesvio(Filtro::codigoDesvioNoContesta) }
        findViewById<Button>(R.id.btnQuitarDesvios).setOnClickListener { abrirMarcador(Filtro.CODIGO_QUITAR_DESVIOS) }
        findViewById<Button>(R.id.btnGuardar).setOnClickListener { guardar(enviar = true) }

        findViewById<Spinner>(R.id.personaje).adapter =
            ArrayAdapter(this, android.R.layout.simple_spinner_dropdown_item, personajes.map { it.second })

        cargar()
        Bromas(this, ajustes)
    }

    override fun onResume() {
        super.onResume()
        // Activar o desafiliarse cambia estos datos desde otra pantalla.
        findViewById<EditText>(R.id.numeroAduana).setText(ajustes.numeroAduana)
        findViewById<EditText>(R.id.servidorUrl).setText(ajustes.servidorUrl)
        findViewById<EditText>(R.id.servidorToken).setText(ajustes.servidorToken)
        findViewById<CheckBox>(R.id.aceptoLegal).isChecked = ajustes.legalAceptado == Legal.VERSION
        refrescarEstado()
        refrescarPlan()
        findViewById<TextView>(R.id.registro).text =
            ajustes.registro().joinToString("\n").ifEmpty { "Todavía no hay llamadas filtradas." }
    }

    private fun cargar() {
        findViewById<EditText>(R.id.numeroAduana).setText(ajustes.numeroAduana)
        findViewById<Spinner>(R.id.personaje).setSelection(
            personajes.indexOfFirst { it.first == ajustes.personaje }.coerceAtLeast(0)
        )
        findViewById<RadioGroup>(R.id.picardia).check(if (ajustes.nivelPicardia == 1) R.id.picardia1 else R.id.picardia0)
        findViewById<MaterialSwitch>(R.id.trolearSpam).isChecked = ajustes.trolearSpam
        findViewById<MaterialSwitch>(R.id.trolearCobranza).isChecked = ajustes.trolearCobranza
        findViewById<MaterialSwitch>(R.id.serie500).isChecked = ajustes.bloquearSerie500
        findViewById<EditText>(R.id.minutos).setText(ajustes.minutosTroleo.toString())
        findViewById<EditText>(R.id.palabrasOk).setText(ajustes.palabrasPermitidas)
        findViewById<EditText>(R.id.palabrasNo).setText(ajustes.palabrasBloqueadas)
        findViewById<EditText>(R.id.listaNegra).setText(ajustes.listaNegra.joinToString(", "))
        findViewById<EditText>(R.id.servidorUrl).setText(ajustes.servidorUrl)
        findViewById<EditText>(R.id.servidorToken).setText(ajustes.servidorToken)
    }

    private fun guardar(enviar: Boolean) {
        ajustes.numeroAduana = texto(R.id.numeroAduana)
        ajustes.personaje = personajes[findViewById<Spinner>(R.id.personaje).selectedItemPosition].first
        ajustes.nivelPicardia = if (findViewById<RadioGroup>(R.id.picardia).checkedRadioButtonId == R.id.picardia1) 1 else 0
        ajustes.trolearSpam = findViewById<MaterialSwitch>(R.id.trolearSpam).isChecked
        ajustes.trolearCobranza = findViewById<MaterialSwitch>(R.id.trolearCobranza).isChecked
        ajustes.bloquearSerie500 = findViewById<MaterialSwitch>(R.id.serie500).isChecked
        ajustes.minutosTroleo = texto(R.id.minutos).replace(",", ".").toFloatOrNull()?.coerceIn(0.5f, 1.5f) ?: 1f
        ajustes.palabrasPermitidas = texto(R.id.palabrasOk)
        ajustes.palabrasBloqueadas = texto(R.id.palabrasNo)
        ajustes.listaNegra = texto(R.id.listaNegra).split(",").toSet()
        ajustes.servidorUrl = texto(R.id.servidorUrl)
        ajustes.servidorToken = texto(R.id.servidorToken)
        refrescarEstado()

        if (!enviar) return
        if (ajustes.plan()?.activado == true) {
            // La central todavía guarda un solo personaje para todos; lo del cliente queda en su teléfono.
            aviso("Guardado en tu teléfono ✅")
            return
        }
        if (ajustes.servidorUrl.isEmpty() || ajustes.servidorToken.isEmpty()) {
            aviso("Guardado en el teléfono. Falta la dirección o el token del servidor.")
            return
        }
        if (!Filtro.urlServidorValida(ajustes.servidorUrl)) {
            aviso("La dirección del servidor debe empezar con https:// (sin :8080).")
            return
        }
        val url = ajustes.servidorUrl
        val token = ajustes.servidorToken
        val cuerpo = ajustes.comoJsonServidor().toString()
        thread {
            val resultado = try {
                val c = URL("$url/ajustes").openConnection() as HttpURLConnection
                c.requestMethod = "POST"
                c.connectTimeout = 8000
                c.readTimeout = 8000
                c.doOutput = true
                c.setRequestProperty("Content-Type", "application/json")
                c.setRequestProperty("X-Token", token)
                c.outputStream.use { it.write(cuerpo.toByteArray()) }
                val codigo = c.responseCode
                c.disconnect()
                if (codigo in 200..299) "Guardado y enviado al servidor ✅" else "El servidor respondió $codigo"
            } catch (e: Exception) {
                "No se pudo conectar al servidor: ${e.message}"
            }
            runOnUiThread { aviso(resultado) }
        }
    }

    /** Muestra lo último que se supo del plan y lo actualiza con la central si se puede. */
    private fun refrescarPlan() {
        val pintar = { findViewById<TextView>(R.id.miPlan).text = Planes.resumen(ajustes.plan()) }
        pintar()
        val central = Central(ajustes)
        if (!central.conectada) return
        thread {
            if (runCatching { central.plan() }.isSuccess) runOnUiThread { pintar() }
        }
    }

    /** Sin aceptar no se activa el filtro, no se leen contactos y no sale nada al servidor. */
    private fun pedirLegal() {
        val acepto = ajustes.legalAceptado == Legal.VERSION
        for (id in listOf(R.id.btnRol, R.id.btnContactos, R.id.btnDesvioOcupado, R.id.btnDesvioNoContesta, R.id.btnGuardar))
            findViewById<Button>(id).isEnabled = acepto
    }

    private fun solicitarRol() {
        val rm = getSystemService(RoleManager::class.java)
        if (rm.isRoleAvailable(RoleManager.ROLE_CALL_SCREENING) && !rm.isRoleHeld(RoleManager.ROLE_CALL_SCREENING)) {
            pedirRol.launch(rm.createRequestRoleIntent(RoleManager.ROLE_CALL_SCREENING))
        } else {
            refrescarEstado()
        }
    }

    private fun refrescarEstado() {
        val rm = getSystemService(RoleManager::class.java)
        val rol = rm.isRoleHeld(RoleManager.ROLE_CALL_SCREENING)
        val contactos = checkSelfPermission(Manifest.permission.READ_CONTACTS) == PackageManager.PERMISSION_GRANTED
        val aduana = ajustes.numeroAduana.isNotBlank()
        val lineas = listOf(
            (if (rol) "✅" else "❌") + " Filtro de llamadas activo",
            (if (contactos) "✅" else "❌") + " Acceso a contactos (sin esto, todo suena normal)",
            (if (aduana) "✅" else "⚠️") + " Número de la Aduana" + if (aduana) "" else " (sin él, los desconocidos suenan normal)",
        )
        findViewById<TextView>(R.id.estado).text = lineas.joinToString("\n")
    }

    private fun marcarDesvio(codigo: (String) -> String) {
        guardar(enviar = false)
        if (ajustes.numeroAduana.isBlank()) {
            aviso("Primero escribe el número de la Aduana.")
            return
        }
        abrirMarcador(codigo(ajustes.numeroAduana))
    }

    /** Abre el marcador con el código listo; el usuario presiona llamar. */
    private fun abrirMarcador(codigo: String) {
        startActivity(Intent(Intent.ACTION_DIAL, Uri.parse("tel:" + Uri.encode(codigo))))
    }

    private fun texto(id: Int) = findViewById<EditText>(id).text.toString().trim()

    private fun aviso(msg: String) = Toast.makeText(this, msg, Toast.LENGTH_LONG).show()
}
