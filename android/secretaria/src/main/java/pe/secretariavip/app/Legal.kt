package pe.secretariavip.app

import android.app.Activity
import android.content.Intent
import android.net.Uri
import android.text.Html
import android.text.Spanned
import android.widget.Toast

/** Documentos legales: los sirve el servidor (secretaria/legal.py), así siempre se lee la versión vigente. */
object Legal {
    private fun enlace(ruta: String) = "${BuildConfig.SERVIDOR}/app/$ruta"

    val DOCUMENTOS = listOf(
        "Política de Privacidad" to "privacidad",
        "Términos y Condiciones" to "terminos",
        "Contrato de Encargo (PDF)" to "contrato-encargo.pdf",
    )

    fun casilla(): Spanned = Html.fromHtml(
        "He leído y acepto los <a href=\"${enlace("terminos")}\">Términos y Condiciones</a> y la " +
            "<a href=\"${enlace("privacidad")}\">Política de Privacidad</a>.", Html.FROM_HTML_MODE_LEGACY)

    fun abrir(desde: Activity, ruta: String) {
        runCatching { desde.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(enlace(ruta)))) }
            .onFailure { Toast.makeText(desde, "No encontré un navegador para abrirlo", Toast.LENGTH_LONG).show() }
    }
}
