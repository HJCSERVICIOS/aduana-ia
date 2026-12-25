package pe.secretariavip.app

import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.text.InputType
import android.text.method.LinkMovementMethod
import android.view.Gravity
import android.view.WindowManager
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import org.json.JSONObject
import kotlin.concurrent.thread

/**
 * Entrar con el celular y el código de 6 números que llega por WhatsApp. Sin contraseñas.
 * La primera vez se entra con el código de ACTIVACIÓN (ABCD-EFGH), que llega al WhatsApp apenas se confirma el pago.
 */
class EntrarActivity : AppCompatActivity() {
    private lateinit var cofre: Cofre
    private lateinit var celular: EditText
    private lateinit var codigo: EditText
    private lateinit var boton: Button
    private lateinit var mensaje: TextView
    private lateinit var tengoCodigo: Button
    private lateinit var acepto: CheckBox
    private var esperandoCodigo = false
    private var activando = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.setFlags(WindowManager.LayoutParams.FLAG_SECURE, WindowManager.LayoutParams.FLAG_SECURE)
        cofre = Cofre(this)
        if (cofre.leer(Cofre.LLAVE) != null) { abrirInicio(); return }

        val p = (24 * resources.displayMetrics.density).toInt()
        val raiz = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(p, p * 2, p, p) }
        raiz.addView(TextView(this).apply { text = "Secretaria VIP"; textSize = 26f; gravity = Gravity.CENTER })
        mensaje = TextView(this).apply { text = "Escriba su número de celular"; textSize = 17f; setPadding(0, p, 0, p / 2) }
        celular = EditText(this).apply { hint = "987 654 321"; inputType = InputType.TYPE_CLASS_PHONE }
        codigo = EditText(this).apply {
            hint = "Código de 6 números"; inputType = InputType.TYPE_CLASS_NUMBER; visibility = android.view.View.GONE
        }
        boton = Button(this).apply { text = "Pedir código por WhatsApp"; setOnClickListener { siguiente() } }
        tengoCodigo = Button(this).apply { text = "Tengo un código de activación"; setOnClickListener { modoActivar(!activando) } }
        // Llega sin marcar: la marca él antes de activar. Los nombres abren el documento en el navegador.
        acepto = CheckBox(this).apply {
            text = Legal.casilla(); textSize = 16f; movementMethod = LinkMovementMethod.getInstance()
            visibility = android.view.View.GONE
        }
        listOf(mensaje, celular, codigo, acepto, boton, tengoCodigo).forEach(raiz::addView)
        setContentView(raiz)
    }

    private fun modoActivar(si: Boolean) {
        activando = si
        esperandoCodigo = false
        celular.isEnabled = true
        codigo.setText("")
        codigo.visibility = if (si) android.view.View.VISIBLE else android.view.View.GONE
        acepto.visibility = codigo.visibility
        codigo.hint = if (si) "Código: ABCD-EFGH" else "Código de 6 números"
        codigo.inputType = if (si) InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS or
            InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS else InputType.TYPE_CLASS_NUMBER
        mensaje.text = if (si) "Escriba su celular y el código de activación que le llegó por WhatsApp al pagar"
            else "Escriba su número de celular"
        boton.text = if (si) "Activar mi Secretaria VIP" else "Pedir código por WhatsApp"
        tengoCodigo.text = if (si) "Ya la activé antes" else "Tengo un código de activación"
    }

    private fun siguiente() {
        val cel = celular.text.toString()
        val conCodigo = activando || esperandoCodigo
        if (activando && !acepto.isChecked) {
            mensaje.text = "Marque que leyó y acepta los Términos y Condiciones y la Política de Privacidad"
            return
        }
        boton.isEnabled = false
        tengoCodigo.isEnabled = false
        thread {
            val res = runCatching {
                if (!conCodigo) {
                    Servidor.post("/app/codigo", JSONObject().put("celular", cel))
                } else {
                    val equipo = "${Build.MANUFACTURER} ${Build.MODEL}"
                    Servidor.post(if (activando) "/app/activar" else "/app/entrar", JSONObject()
                        .put("celular", cel).put("codigo", codigo.text.toString()).put("equipo", equipo)
                        .put("acepto", acepto.isChecked))
                }
            }
            runOnUiThread {
                boton.isEnabled = true
                tengoCodigo.isEnabled = true
                res.onFailure { mensaje.text = it.message ?: "Sin conexión. Intente de nuevo." }
                res.onSuccess { j ->
                    if (!conCodigo) {
                        esperandoCodigo = true
                        mensaje.text = j.optString("mensaje")
                        celular.isEnabled = false
                        codigo.visibility = android.view.View.VISIBLE
                        boton.text = "Entrar"
                    } else {
                        cofre.guardar(Cofre.LLAVE, j.getString("llave"))
                        abrirInicio()
                    }
                }
            }
        }
    }

    private fun abrirInicio() {
        startActivity(Intent(this, InicioActivity::class.java))
        finish()
    }
}
