package pe.aduanaia.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PlanesTest {
    private val nuevo = EstadoPlan("", false, "", "", true, 0, 0)
    private val basico = EstadoPlan("basico", false, "2027-01-24T10:00:00-05:00", "", false, 10, 7)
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

    @Test fun `la prueba usada ya no se ofrece`() {
        assertEquals(4, Planes.visibles(nuevo).size)
        assertEquals(listOf("basico", "plus", "full"), Planes.visibles(basico).map { it.clave })
    }

    @Test fun `el resumen dice cuantas quedan y que falta pagar`() {
        assertEquals(
            "Básico · hasta el 24/01/2027\nTe quedan 7 de 10 troleadas este mes\n" +
                "Elegiste Full: se activa cuando se confirme el pago.",
            Planes.resumen(basico.copy(pendiente = "full")),
        )
        assertEquals("Todavía no tienes un plan.", Planes.resumen(nuevo))
    }
}
