package pe.secretariavip.app.voz

import java.text.Normalizer

/**
 * Decide si una frase (ya pasada a texto) es para ella y separa la orden.
 *
 * Héctor 19-dic: la palabra clave es «secretaria» (o «secretario»); el nombre es secundario, cada cliente le
 * pone el que quiera. Para no despertarse con «la secretaria del colegio llamó», la palabra tiene que ir AL
 * INICIO de la frase (se permite «oye», «hola», «a ver» antes). Si después viene su nombre, se salta.
 *
 * Whisper se equivoca con los nombres («Secretaria en la hora» por «Secretaria Laura», «Yeceña» por «Yesenia»):
 * por eso el nombre se compara por SONIDO (c/s/z, ll/y, b/v, sin h ni tildes).
 * Sin Android: se prueba con JUnit (DespertadorTest).
 */
class Despertador(palabra: String, nombre: String) {
    /** null = no era para ella. orden = lo que dijo después de «secretaria (nombre)» ("" = solo la llamó). */
    data class Llamado(val orden: String)

    private val palabraSonido = sonido(palabra.ifBlank { "secretaria" }).dropLast(1)  // «secretari»: a u o
    private val nombreSonido = sonido(nombre)

    fun revisar(texto: String): Llamado? {
        val palabras = Regex("[\\p{L}\\p{N}]+").findAll(texto).toList()
        var i = 0
        while (i < palabras.size && i < 3 && sonido(palabras[i].value) in SALUDOS) i++
        if (i >= palabras.size || !esClave(palabras[i].value)) return null
        return Llamado(ordenDesde(texto, palabras, i))
    }

    /**
     * Vosk ya confirmó que la llamaron; Whisper transcribió esa misma frase. Devuelve la orden aunque Whisper
     * haya puesto algo antes («Y secretaria…»). "" = solo la llamó (o Whisper no la oyó: suena el tono).
     */
    fun ordenTrasLlamado(texto: String): String {
        revisar(texto)?.let { return it.orden }
        val palabras = Regex("[\\p{L}\\p{N}]+").findAll(texto).toList()
        val i = palabras.indexOfFirst { esClave(it.value) }
        return if (i < 0) "" else ordenDesde(texto, palabras, i)
    }

    private fun esClave(p: String): Boolean {
        val s = sonido(p)
        return s.length >= palabraSonido.length - 1 && s.length <= palabraSonido.length + 3 &&
            distancia(s.take(palabraSonido.length), palabraSonido) <= 2
    }

    /** Lo que va después de la palabra clave (y del nombre, si lo dijo). */
    private fun ordenDesde(texto: String, palabras: List<MatchResult>, i: Int): String {
        var ultima = palabras[i]
        val resto = palabras.drop(i + 1).take(4)
        if (nombreSonido.length >= 2 && resto.isNotEmpty()) {
            // lo que viene después de «secretaria», junto y por sonido: «en la hora» → «enlaora»
            var junto = ""
            val finDePalabra = mutableListOf<Int>()   // dónde termina cada palabra dentro de «junto»
            for (r in resto) {
                junto += sonido(r.value)
                finDePalabra += junto.length
            }
            buscarNombre(junto)?.let { fin -> ultima = resto[finDePalabra.indexOfFirst { it >= fin }.coerceAtLeast(0)] }
        }
        return texto.substring(ultima.range.last + 1).trim()
            .trimStart(',', '.', ';', ':', '!', '?', '¡', '¿', ' ').trim()
    }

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
        /** Lo que se puede decir antes de «secretaria» (por sonido). «la», «mi», «su» NO: hablan DE ella. */
        private val SALUDOS = setOf("oye", "oie", "oiga", "ola", "a", "ber", "ya", "bueno", "eh", "e", "mira", "ei", "ay", "ai")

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
