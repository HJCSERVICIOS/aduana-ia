package pe.aduanaia.app

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity

/**
 * Navegador interno de los documentos legales. Abre la página publicada; si no hay
 * internet o todavía no está publicada, muestra la copia que viene dentro de la app.
 */
class LegalActivity : AppCompatActivity() {

    private lateinit var web: WebView
    private var clavePdf = Legal.TERMINOS

    private val guardarPdf = registerForActivityResult(ActivityResultContracts.CreateDocument("application/pdf")) { uri ->
        if (uri == null) return@registerForActivityResult
        val ok = runCatching {
            assets.open("$clavePdf.pdf").use { de -> contentResolver.openOutputStream(uri)!!.use { de.copyTo(it) } }
        }.isSuccess
        Toast.makeText(this, if (ok) "PDF guardado" else "No se pudo guardar el PDF", Toast.LENGTH_LONG).show()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_legal)
        clavePdf = savedInstanceState?.getString("pdf") ?: clavePdf
        findViewById<Button>(R.id.btnCerrar).setOnClickListener { finish() }
        web = findViewById(R.id.web)   // sin JavaScript: las páginas son solo texto
        web.webViewClient = Cliente()
        val clave = if (intent.getStringExtra(CLAVE) == Legal.PRIVACIDAD) Legal.PRIVACIDAD else Legal.TERMINOS
        web.loadUrl("${getString(R.string.legal_web)}/$clave.html")

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() = if (web.canGoBack()) web.goBack() else finish()
        })
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString("pdf", clavePdf)
    }

    private inner class Cliente : WebViewClient() {
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            val url = request.url
            Legal.pdf(url.path)?.let {
                clavePdf = it
                val titulo = if (it == Legal.TERMINOS) "Términos y Condiciones" else "Política de Privacidad"
                guardarPdf.launch("$titulo - Aduana IA.pdf")
                return true
            }
            if (url.scheme == "file" || url.host == Uri.parse(getString(R.string.legal_web)).host) return false
            runCatching { startActivity(Intent(Intent.ACTION_VIEW, url)) }
            return true
        }

        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) = copia(request)

        override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, r: WebResourceResponse) = copia(request)

        private fun copia(request: WebResourceRequest) {
            if (!request.isForMainFrame || request.url.scheme == "file") return
            val clave = if (request.url.path.orEmpty().contains(Legal.PRIVACIDAD)) Legal.PRIVACIDAD else Legal.TERMINOS
            web.loadUrl("file:///android_asset/$clave.html")
        }
    }

    companion object {
        const val CLAVE = "clave"
    }
}
