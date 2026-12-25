package pe.aduanaia.app

import org.junit.Assert.assertEquals
import org.junit.Test

class FiltroTest {
    private fun entrada(
        numero: String?, contacto: Boolean = false, aduana: String = "014567890",
        negra: Set<String> = emptySet(), s500: Boolean = false, broma: Boolean = false,
    ) = EntradaFiltro(numero, contacto, aduana, negra, s500, broma)

    @Test fun contactoVaALaAduanaSoloConBromaAceptada() {
        assertEquals(Veredicto.PASA, Filtro.decidir(entrada("999111222", contacto = true, negra = setOf("999111222"))))
        assertEquals(Veredicto.A_LA_ADUANA, Filtro.decidir(entrada("999111222", contacto = true, broma = true)))
        assertEquals(Veredicto.PASA, Filtro.decidir(entrada("999111222", contacto = true, broma = true, aduana = "")))
        assertEquals(Veredicto.PASA, Filtro.decidir(entrada("105", contacto = true, broma = true)))
    }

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

    @Test fun emergenciaSiemprePasa() {
        assertEquals(Veredicto.PASA, Filtro.decidir(entrada("105")))
        assertEquals(Veredicto.PASA, Filtro.decidir(entrada("116", negra = setOf("116"))))
        assertEquals(Veredicto.PASA, Filtro.decidir(entrada("01106")))
    }

    @Test fun numeroQueEmpiezaComoEmergenciaNoEsEmergencia() =
        assertEquals(Veredicto.A_LA_ADUANA, Filtro.decidir(entrada("+51 105 111 222")))

    @Test fun servidorSoloHttps() {
        assertEquals(true, Filtro.urlServidorValida("https://api.aduana.pe"))
        assertEquals(false, Filtro.urlServidorValida("http://1.2.3.4:8080"))
        assertEquals(false, Filtro.urlServidorValida("https://1.2.3.4:8080"))
    }
}
