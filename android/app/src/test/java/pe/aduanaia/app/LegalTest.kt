package pe.aduanaia.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class LegalTest {
    @Test fun losCorchetesSonEnlaces() {
        assertEquals(
            listOf("Acepto los " to false, "Términos" to true, " y la " to false, "Política" to true, "." to false),
            Legal.separar("Acepto los [Términos] y la [Política]."),
        )
    }

    @Test fun soloNuestrosPdf() {
        assertEquals("privacidad", Legal.pdf("/android_asset/privacidad.pdf"))
        assertEquals("terminos", Legal.pdf("/terminos.pdf"))
        assertNull(Legal.pdf("/otro.pdf"))
        assertNull(Legal.pdf("/terminos.html"))
    }
}
