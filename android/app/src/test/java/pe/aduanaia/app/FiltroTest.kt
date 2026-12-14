package pe.aduanaia.app

import org.junit.Assert.assertEquals
import org.junit.Test

class FiltroTest {
    private fun entrada(
        numero: String?, contacto: Boolean = false, aduana: String = "014567890",
        negra: Set<String> = emptySet(), s500: Boolean = false,
    ) = EntradaFiltro(numero, contacto, aduana, negra, s500)

    @Test fun contactoPasa() = assertEquals(Veredicto.PASA, Filtro.decidir(entrada("+51999111222", contacto = true)))

    @Test fun numeroDeLaAduanaSiemprePasa() =
        assertEquals(Veredicto.PASA, Filtro.decidir(entrada("014567890")))

    @Test fun fijoDeLimaConCodigoPaisEsElMismoNumero() =
        assertEquals(Veredicto.PASA, Filtro.decidir(entrada("+5114567890")))

    @Test fun desconocidoVaALaAduana() =
        assertEquals(Veredicto.A_LA_ADUANA, Filtro.decidir(entrada("+51 999 111 222")))

    @Test fun ocultoVaALaAduana() = assertEquals(Veredicto.A_LA_ADUANA, Filtro.decidir(entrada(null)))

    @Test fun sinAduanaNadaSeRechaza() =
        assertEquals(Veredicto.PASA, Filtro.decidir(entrada("999111222", aduana = "")))

    @Test fun listaNegraSeBloquea() =
        assertEquals(Veredicto.BLOQUEADA, Filtro.decidir(entrada("+51999111222", negra = setOf("999111222"))))

    @Test fun serie500SoloSiEstaActivada() {
        assertEquals(Veredicto.BLOQUEADA, Filtro.decidir(entrada("500123456", s500 = true)))
        assertEquals(Veredicto.A_LA_ADUANA, Filtro.decidir(entrada("500123456", s500 = false)))
    }

    @Test fun codigosDeDesvio() {
        assertEquals("**67*+51999111222#", Filtro.codigoDesvioOcupado("999 111 222"))
        assertEquals("**61*+5114567890#", Filtro.codigoDesvioNoContesta("014567890"))
    }
}
