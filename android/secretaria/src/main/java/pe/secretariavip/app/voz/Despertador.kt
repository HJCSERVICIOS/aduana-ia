package pe.secretariavip.app.voz

import java.text.Normalizer

/**
 * Decide si una frase (ya pasada a texto por Whisper) es «secretaria + nombre» y separa la orden.
 *
 * Whisper dentro del celular se equivoca con los nombres: en las pruebas oyó «Secretaria en la hora» por
 * «Secretaria Laura» y «Secretaría de Yeceña» por «Secretaria Yesenia». Por eso se compara por SONIDO
 * (c/s/z, ll/y, b/v, sin h ni tildes) y se aceptan 1 o 2 letras distintas según lo largo del nombre.
 * Sin Android: se prueba con JUnit (DespertadorTest).
 */
class Despertador(palabra: String, nombre: String) {
    /** null = no era para ella. orden = lo que dijo después del nombre ("" = solo la llamó). */
    data class Llamado(val orden: String)

    private val palabraSonido = sonido(palabra.ifBlank { "secretaria" }).dropLast(1)  // «secretari»: a u o
    private val nombreSonido = sonido(nombre)

    val listo: Boolean get() = nombreSonido.length >= 2

    fun revisar(texto: String): Llamado? {
        if (!listo) return null
        val palabras = Regex("[\\p{L}\\p{N}]+").findAll(texto).toList()
        for ((i, p) in palabras.withIndex()) {
            val s = sonido(p.value)
            if (s.length < palabraSonido.length - 1 || distancia(s.take(palabraSonido.length), palabraSonido) > 2) continue
            // lo que viene después de «secretaria», junto y por sonido: «en la hora» → «enlaora»
            val resto = palabras.drop(i + 1).take(4)
            if (resto.isEmpty()) continue
            var junto = ""
            val finDePalabra = mutableListOf<Int>()   // dónde termina cada palabra dentro de «junto»
            for (r in resto) {
                junto += sonido(r.value)
                finDePalabra += junto.length
            }
            val fin = buscarNombre(junto) ?: continue
            // la orden empieza en la primera palabra que termina después del nombre
            val k = finDePalabra.indexOfFirst { it >= fin }
            val ultima = resto[k.coerceAtLeast(0)]
            val orden = texto.substring(ultima.range.last + 1).trim().trimStart(',', '.', ';', ':', '!', '?', '¡', '¿', ' ')
            return Llamado(orden.trim())
        }
        return null
    }

    /**
     * Vosk ya confirmó que la llamaron; Whisper transcribió esa misma frase. Devuelve lo que dijo DESPUÉS del
     * nombre (la orden), aunque Whisper haya entendido mal el nombre. "" = solo la llamó.
     */
    fun ordenTrasLlamado(texto: String): String {
        revisar(texto)?.let { return it.orden }
        val palabras = Regex("[\\p{L}\\p{N}]+").findAll(texto).toList()
        val i = palabras.indexOfFirst {
            val s = sonido(it.value)
            s.length >= palabraSonido.length - 1 && distancia(s.take(palabraSonido.length), palabraSonido) <= 2
        }
        if (i < 0) return ""
        val saltar = i + 1 + palabrasDelNombre
        if (saltar >= palabras.size) return ""
        return texto.substring(palabras[saltar - 1].range.last + 1).trim()
            .trimStart(',', '.', ';', ':', '!', '?', '¡', '¿', ' ').trim()
    }

    private val palabrasDelNombre = nombre.split(" ").count { it.isNotBlank() }.coerceAtLeast(1)

    /** ¿El nombre está al principio de «junto» (saltando hasta 3 letras como «de», «en»)? Devuelve dónde acaba. */
    private fun buscarNombre(junto: String): Int? {
        val n = nombreSonido.length
        val tope = when {
            n <= 3 -> 0
            n <= 5 -> 1
            else -> 2
        }
        var mejor: Pair<Int, Int>? = null   // (distancia, fin)
        for (inicio in 0..minOf(3, junto.length - 1)) {
            for (largo in (n - tope).coerceAtLeast(1)..(n + tope)) {
                if (inicio + largo > junto.length) break
                val d = distancia(junto.substring(inicio, inicio + largo), nombreSonido)
                if (d <= tope && (mejor == null || d < mejor.first)) mejor = d to inicio + largo
            }
        }
        return mejor?.second
    }

    companion object {
        /** Cómo suena, sin tildes ni mayúsculas: «Yeceña» → «yesena», «Llanos» → «yanos», «Hugo» → «ugo». */
        fun sonido(t: String): String {
            var s = Normalizer.normalize(t.lowercase(), Normalizer.Form.NFD)
                .replace("ñ", "n").replace(Regex("\\p{Mn}+"), "").replace(Regex("[^a-z]"), "")
            s = s.replace("ll", "y").replace("qu", "k").replace("gue", "ge").replace("gui", "gi")
                .replace(Regex("c(?=[ei])"), "s").replace("z", "s").replace("c", "k")
                .replace("v", "b").replace("w", "u").replace("h", "").replace("x", "ks")
                .replace(Regex("(.)\\1+"), "$1")
            return s
        }

        /** Letras distintas entre dos palabras (Levenshtein). */
        fun distancia(a: String, b: String): Int {
            var previa = IntArray(b.length + 1) { it }
            for (i in 1..a.length) {
                val fila = IntArray(b.length + 1)
                fila[0] = i
                for (j in 1..b.length) {
                    fila[j] = minOf(previa[j] + 1, fila[j - 1] + 1, previa[j - 1] + if (a[i - 1] == b[j - 1]) 0 else 1)
                }
                previa = fila
            }
            return previa[b.length]
        }
    }
}
