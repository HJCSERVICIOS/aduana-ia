package pe.aduanaia.app

import android.content.Context
import android.content.Intent
import android.text.SpannableStringBuilder
import android.text.Spanned
import android.text.method.LinkMovementMethod
import android.text.style.ClickableSpan
import android.view.View
import android.widget.CheckBox
import android.widget.TextView

/** Términos y Condiciones y Política de Privacidad. */
object Legal {
    const val TERMINOS = "terminos"
    const val PRIVACIDAD = "privacidad"

    // Igual que servidor/herramientas/legal/datos.json (lo revisa tests/test_legal.py).
    // Al cambiarla, la app vuelve a pedir que acepten.
    const val VERSION = "2026-12-25"

    fun abrir(contexto: Context, clave: String) =
        contexto.startActivity(Intent(contexto, LegalActivity::class.java).putExtra(LegalActivity.CLAVE, clave))

    /** Pone el texto de la casilla con sus dos enlaces. Van fuera de la casilla: tocarlos no la marca. */
    fun enlazar(texto: TextView, casilla: CheckBox) {
        val partes = separar(texto.context.getString(R.string.legal_acepto))
        val claves = listOf(TERMINOS, PRIVACIDAD).iterator()
        val s = SpannableStringBuilder()
        for ((parte, esEnlace) in partes) {
            val desde = s.length
            s.append(parte)
            if (!esEnlace) continue
            val clave = claves.next()
            s.setSpan(object : ClickableSpan() {
                override fun onClick(v: View) = abrir(v.context, clave)
            }, desde, s.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
        }
        texto.text = s
        texto.movementMethod = LinkMovementMethod.getInstance()
        casilla.contentDescription = s.toString()
    }

    /** "acepto los [Términos]." -> ("acepto los ", no), ("Términos", enlace), (".", no) */
    fun separar(texto: String): List<Pair<String, Boolean>> =
        texto.split('[', ']').mapIndexed { i, t -> t to (i % 2 == 1) }.filter { it.first.isNotEmpty() }

    /** "https://x/privacidad.pdf" -> "privacidad"; null si no es uno de nuestros PDF. */
    fun pdf(ruta: String?): String? =
        ruta?.substringAfterLast('/')?.takeIf { it.endsWith(".pdf") }?.removeSuffix(".pdf")
            ?.takeIf { it == TERMINOS || it == PRIVACIDAD }
}
