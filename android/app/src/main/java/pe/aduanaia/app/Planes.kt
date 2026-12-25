package pe.aduanaia.app

/**
 * Planes que muestra la app. Quien manda es la central (servidor/app/planes.py):
 * ella guarda qué plan está encendido y cuántas troleadas quedan.
 * servidor/tests/test_planes.py revisa que nombres, precios y troleadas coincidan.
 */
data class Plan(
    val clave: String,
    val nombre: String,
    val precio: String,          // soles al mes, con IGV; "0" = gratis
    val troleadas: Int,
    val incluye: List<String>,
    val recomendado: Boolean = false,
)

data class EstadoPlan(
    val plan: String,            // "" = ninguno encendido
    val vencido: Boolean,
    val vence: String,           // ISO, "" si no hay plan
    val pendiente: String,       // elegido, falta el pago
    val pruebaDisponible: Boolean,
    val tope: Int,
    val quedan: Int,
    // Solo si la app se activó con un código de compra
    val activado: Boolean = false,
    val garantiaHasta: String = "",   // ISO mientras corren los 7 días con devolución
    val renueva: Boolean = true,
    val devolucion: Double = 0.0,     // soles que Aduana todavía le debe
)

object Planes {
    val TODOS = listOf(
        Plan("prueba", "Prueba", "0", 2, listOf(
            "7 días gratis, una sola vez",
            "Bloqueo de llamadas molestas",
            "2 troleadas con los abuelitos grabados",
        )),
        Plan("basico", "Básico", "19,90", 10, listOf(
            "Bloqueo de llamadas molestas",
            "10 troleadas en vivo al mes",
            "Resumen semanal por WhatsApp",
        )),
        Plan("plus", "Plus", "29,90", 30, listOf(
            "Bloqueo de llamadas molestas",
            "30 troleadas en vivo al mes",
            "10 audios de tus troleadas por WhatsApp",
            "Resumen semanal por WhatsApp",
        ), recomendado = true),
        Plan("full", "Full", "39,90", 60, listOf(
            "Bloqueo de llamadas molestas",
            "60 troleadas en vivo al mes",
            "20 audios de tus troleadas por WhatsApp",
            "Tú eliges a quién trolear",
            "Resumen semanal por WhatsApp",
        )),
    )

    fun buscar(clave: String): Plan? = TODOS.find { it.clave == clave }

    /** La prueba desaparece cuando ya se usó, salvo que sea el plan de ahora. */
    fun visibles(e: EstadoPlan?): List<Plan> =
        TODOS.filter { it.clave != "prueba" || e == null || e.pruebaDisponible || e.plan == "prueba" }

    fun precio(p: Plan): String = if (p.precio == "0") "Gratis" else "S/ ${p.precio} al mes"

    fun textoBoton(p: Plan?, e: EstadoPlan?): String = when {
        p == null -> "Elige un plan"
        p.clave == e?.plan -> if (e.pendiente.isEmpty()) "Este es tu plan" else "Quedarme con ${p.nombre}"
        p.clave == e?.pendiente -> "Ya lo elegiste: falta el pago"
        p.clave == "prueba" -> "Empezar mi prueba gratis"
        else -> "Elegir ${p.nombre}"
    }

    fun puedeElegir(p: Plan?, e: EstadoPlan?, aceptaReglas: Boolean): Boolean {
        if (p == null || !aceptaReglas) return false
        if (p.clave == e?.pendiente) return false
        return p.clave != e?.plan || e.pendiente.isNotEmpty()
    }

    /** Se puede desafiliar quien activó con código y no lo ha hecho ya. */
    fun puedeDesafiliarse(e: EstadoPlan?): Boolean = e != null && e.activado && e.renueva && e.plan.isNotEmpty()

    /** Lo que se le explica antes de confirmar. */
    fun avisoDesafiliar(e: EstadoPlan): String =
        if (e.garantiaHasta.isNotEmpty())
            "Estás en tus 7 días de prueba (hasta el ${fecha(e.garantiaHasta)}). Aduana se apaga ahora y te devolvemos todo lo que pagaste."
        else
            "Tus 7 días de prueba ya pasaron, así que no hay devolución. Aduana sigue funcionando hasta el ${fecha(e.vence)} y después no se renueva."

    /** Lo que se lee en «Mi plan». `null` = la central todavía no respondió nunca. */
    fun resumen(e: EstadoPlan?): String {
        if (e != null && e.devolucion > 0 && e.plan.isEmpty())
            return "Te desafiliaste. Te vamos a devolver S/ ${"%.2f".format(e.devolucion).replace('.', ',')}."
        if (e == null) return "Elige cuántas troleadas quieres al mes."
        val plan = buscar(e.plan)
        val lineas = mutableListOf<String>()
        when {
            plan != null -> {
                lineas += "${plan.nombre} · hasta el ${fecha(e.vence)}"
                lineas += "Te quedan ${e.quedan} de ${e.tope} troleadas" +
                    if (plan.clave == "prueba") "" else " este mes"
                if (e.garantiaHasta.isNotEmpty()) lineas += "Prueba con devolución hasta el ${fecha(e.garantiaHasta)}"
                if (!e.renueva) lineas += "No se renueva: te desafiliaste."
            }
            e.vencido -> lineas += "Tu plan venció. Elige uno para que los abuelitos vuelvan a contestar."
            e.pendiente.isEmpty() -> lineas += "Todavía no tienes un plan."
        }
        buscar(e.pendiente)?.let { lineas += "Elegiste ${it.nombre}: se activa cuando se confirme el pago." }
        return lineas.joinToString("\n")
    }

    /** "2027-01-24T10:00:00-05:00" -> "24/01/2027". */
    fun fecha(iso: String): String {
        val p = iso.take(10).split("-")
        return if (p.size == 3) "${p[2]}/${p[1]}/${p[0]}" else iso
    }
}
