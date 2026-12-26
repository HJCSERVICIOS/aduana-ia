package pe.aduanaia.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PlanesTest {
    private val nuevo = EstadoPlan("", false, "", "", 0, 0)
    private val basico = EstadoPlan("basico", false, "2027-01-24T10:00:00-05:00", "", 10, 7)
    private val full = Planes.buscar("full")

    @Test fun `sin aceptar las reglas no se elige`() {
        assertFalse(Planes.puedeElegir(full, nuevo, false))
        assertTrue(Planes.puedeElegir(full, nuevo, true))
    }

    @Test fun `no se vuelve a elegir el plan actual ni el pendiente`() {
        assertFalse(Planes.puedeElegir(Planes.buscar("basico"), basico, true))
        assertFalse(Planes.puedeElegir(full, basico.copy(pendiente = "full"), true))
    }

    @Test fun `puede arrepentirse y quedarse con el actual`() {
        val e = basico.copy(pendiente = "full")
        assertTrue(Planes.puedeElegir(Planes.buscar("basico"), e, true))
        assertEquals("Quedarme con Básico", Planes.textoBoton(Planes.buscar("basico"), e))
    }

    @Test fun `en la prueba avisa la troleada gratis de hoy`() {
        val e = enPrueba.copy(regaloHasta = "2027-01-01T00:00:00-05:00", regaloHoy = true)
        assertTrue(Planes.resumen(e).contains("hoy tienes 1 troleada gratis"))
        assertTrue(Planes.resumen(e.copy(regaloHoy = false)).contains("ya se usó"))
        assertFalse(Planes.resumen(enPrueba).contains("gratis"))
    }

    @Test fun `no hay plan gratis`() {
        assertEquals(listOf("basico", "plus", "full"), Planes.TODOS.map { it.clave })
    }

    @Test fun `el resumen dice cuantas quedan y que falta pagar`() {
        assertEquals(
            "Básico · hasta el 24/01/2027\nTe quedan 7 de 10 troleadas este mes\n" +
                "Elegiste Full: se activa cuando se confirme el pago.",
            Planes.resumen(basico.copy(pendiente = "full")),
        )
        assertEquals("Todavía no tienes un plan.", Planes.resumen(nuevo))
    }

    private val enPrueba = EstadoPlan("plus", false, "2027-01-31T10:00:00-05:00", "", 30, 30,
        activado = true, garantiaHasta = "2027-01-01T10:00:00-05:00")

    @Test fun `desafiliarse en la prueba devuelve todo`() {
        assertTrue(Planes.puedeDesafiliarse(enPrueba))
        assertTrue(Planes.avisoDesafiliar(enPrueba).contains("te devolvemos el mes que pagaste"))
        assertTrue(Planes.resumen(enPrueba).contains("Prueba con devolución hasta el 01/01/2027"))
    }

    @Test fun `despues de la prueba no hay devolucion y sigue hasta vencer`() {
        val e = enPrueba.copy(garantiaHasta = "")
        assertTrue(Planes.avisoDesafiliar(e).contains("no hay devolución"))
        assertTrue(Planes.avisoDesafiliar(e).contains("31/01/2027"))
    }

    @Test fun `el boton solo sale a quien activo con codigo y sigue afiliado`() {
        assertFalse(Planes.puedeDesafiliarse(null))
        assertFalse(Planes.puedeDesafiliarse(enPrueba.copy(activado = false)))
        assertFalse(Planes.puedeDesafiliarse(enPrueba.copy(renueva = false)))
        assertEquals("Te desafiliaste. Te vamos a devolver S/ 29,90.",
            Planes.resumen(enPrueba.copy(plan = "", devolucion = 29.9)))
    }
}
