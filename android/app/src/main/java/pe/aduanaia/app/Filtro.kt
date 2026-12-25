package pe.aduanaia.app

/**
 * Decisión de la Capa 1 (en el teléfono, costo S/ 0).
 * Lógica pura, sin Android, para poder probarla.
 */
enum class Veredicto {
    /** Suena normal en el celular. */
    PASA,
    /** Se rechaza: el operador la desvía al número de la Aduana (desvío por ocupado). */
    A_LA_ADUANA,
    /** Se corta en silencio, no llega a ningún lado. */
    BLOQUEADA,
}

data class EntradaFiltro(
    val numero: String?,          // null u oculto
    val esContacto: Boolean,
    val numeroAduana: String,     // vacío = Aduana no configurada
    val listaNegra: Set<String>,
    val bloquearSerie500: Boolean,
    /** El suscriptor aceptó la responsabilidad de hacerle una broma a este contacto. */
    val bromaAceptada: Boolean = false,
)

object Filtro {

    /** Solo dígitos y sin el 51 de Perú: "+51 999 111 222" -> "999111222". */
    fun normalizar(numero: String?): String {
        var d = numero.orEmpty().filter { it.isDigit() }
        if (d.startsWith("0051")) d = d.drop(2)
        if (d.startsWith("51") && d.length >= 10) {
            val resto = d.drop(2)
            // celular: 9 dígitos que empiezan con 9; fijo: se le pone el 0 del código de área
            return if (resto.length == 9 && resto.startsWith("9")) resto else "0$resto"
        }
        return d
    }

    fun decidir(e: EntradaFiltro): Veredicto {
        val n = normalizar(e.numero)
        val aduana = normalizar(e.numeroAduana)

        // Las transferencias aprobadas llegan desde el número de la Aduana: nunca bloquearlas.
        if (aduana.isNotEmpty() && n == aduana) return Veredicto.PASA
        // Emergencias (PNP, SAMU, Bomberos...): siempre suenan, aunque estén en lista negra.
        if (esEmergencia(n)) return Veredicto.PASA
        // Un contacto siempre suena, salvo que se haya aceptado la responsabilidad de la broma.
        if (e.esContacto) return if (e.bromaAceptada && aduana.isNotEmpty()) Veredicto.A_LA_ADUANA else Veredicto.PASA
        if (n.isNotEmpty() && n in e.listaNegra) return Veredicto.BLOQUEADA
        if (e.bloquearSerie500 && n.startsWith("500") && n.length == 9) return Veredicto.BLOQUEADA
        // Sin Aduana configurada no se rechaza nada desconocido: nunca perder llamadas.
        if (aduana.isEmpty()) return Veredicto.PASA
        return Veredicto.A_LA_ADUANA
    }

    /** PNP 105, SAMU 106, Bomberos 116, EsSalud 117, Minsa 113, Defensa Civil 115,
     *  Policía de Carreteras 110, Línea 100, 911. */
    val EMERGENCIAS = setOf("105", "106", "116", "117", "113", "115", "110", "100", "911")

    fun esEmergencia(numeroNormalizado: String): Boolean {
        val d = numeroNormalizado
        if (d.isEmpty()) return false
        if (d in EMERGENCIAS) return true
        // Con código de Lima delante (01105 o 1105) también cuenta.
        return listOf("01", "1").any { d.startsWith(it) && d.drop(it.length) in EMERGENCIAS }
    }

    /** Solo se aceptan direcciones del servidor con HTTPS. */
    fun urlServidorValida(url: String): Boolean = url.startsWith("https://") && !url.contains(":8080")

    /** Códigos de desvío GSM (marcarlos en el teléfono). */
    fun codigoDesvioOcupado(aduana: String) = "**67*${normalizarConPais(aduana)}#"
    fun codigoDesvioNoContesta(aduana: String) = "**61*${normalizarConPais(aduana)}#"
    fun codigoDesvioInalcanzable(aduana: String) = "**62*${normalizarConPais(aduana)}#"
    const val CODIGO_QUITAR_DESVIOS = "##002#"

    private fun normalizarConPais(n: String): String {
        val d = normalizar(n)
        return when {
            d.length == 9 && d.startsWith("9") -> "+51$d"            // celular
            d.length in 8..9 && d.startsWith("0") -> "+51${d.drop(1)}" // fijo: 01 4567890 -> +5114567890
            else -> d
        }
    }
}
