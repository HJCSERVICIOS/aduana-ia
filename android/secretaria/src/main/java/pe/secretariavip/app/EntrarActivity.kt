package pe.secretariavip.app

import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.text.InputType
import android.view.Gravity
import android.view.WindowManager
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import org.json.JSONObject
import kotlin.concurrent.thread

/** Entrar con el celular y el código de 6 números que llega por WhatsApp. Sin contraseñas. */
class EntrarActivity : AppCompatActivity() {
    private lateinit var cofre: Cofre
    private lateinit var celular: EditText
    private lateinit var codigo: EditText
    private lateinit var boton: Button
    private lateinit var mensaje: TextView
    private var esperandoCodigo = false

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
        listOf(mensaje, celular, codigo, boton).forEach(raiz::addView)
        setContentView(raiz)
    }

    private fun siguiente() {
        val cel = celular.text.toString()
        boton.isEnabled = false
        thread {
            val res = runCatching {
                if (!esperandoCodigo) {
                    Servidor.post("/app/codigo", JSONObject().put("celular", cel))
                } else {
                    val equipo = "${Build.MANUFACTURER} ${Build.MODEL}"
                    Servidor.post("/app/entrar", JSONObject()
                        .put("celular", cel).put("codigo", codigo.text.toString()).put("equipo", equipo))
                }
            }
            runOnUiThread {
                boton.isEnabled = true
                res.onFailure { mensaje.text = it.message ?: "Sin conexión. Intente de nuevo." }
                res.onSuccess { j ->
                    if (!esperandoCodigo) {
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
