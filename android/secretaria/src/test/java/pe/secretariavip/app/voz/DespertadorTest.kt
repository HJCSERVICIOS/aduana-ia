package pe.secretariavip.app.voz

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** Frases reales que devolvió Whisper tiny/base (sherpa-onnx 1.13, español) en la prueba del 19-dic. */
class DespertadorTest {
    private val laura = Despertador("secretaria", "Laura")

    @Test fun soloLaLlama() = assertEquals("", laura.revisar("secretaria laura")?.orden)

    @Test fun conOrden() = assertEquals(
        "recuerda me llamara Pedro Ruiza las 3 de la tarde.",
        laura.revisar("Secretaria Laura, recuerda me llamara Pedro Ruiza las 3 de la tarde.")?.orden)

    @Test fun whisperTinyOyoEnLaHora() = assertEquals(
        "recuerda me llamar a Pedro Ruiz a las 3 de la tarde.",
        laura.revisar("secretaria en la hora, recuerda me llamar a Pedro Ruiz a las 3 de la tarde.")?.orden)

    @Test fun conTildeYSaludo() = assertEquals("anota esto", laura.revisar("Oye, Secretaría Laura: anota esto")?.orden)

    @Test fun hablarDeOtraSecretariaNoLaDespierta() =
        assertNull(laura.revisar("La secretaria del colegio llamó a Laura ayer."))

    @Test fun otroNombreNoLaDespierta() = assertNull(laura.revisar("secretaria Carmen ¿Quién me llamó hoy?"))

    @Test fun sinSecretariaNoLaDespierta() = assertNull(laura.revisar("Laura, ¿ya llegó la señora Carmen?"))

    @Test fun nombreSoloSinSecretariaNiNombre() = assertNull(laura.revisar("secretaria"))

    @Test fun yeseniaMalEscrito() {
        val y = Despertador("secretaria", "Yesenia")
        assertEquals("anota una cita para el jueves.", y.revisar("Secretaría de Yesena, anota una cita para el jueves.")?.orden)
        assertEquals("anota una cita para el jueves.", y.revisar("Secretaria Yeceña, anota una cita para el jueves.")?.orden)
    }

    @Test fun secretarioHombre() = assertEquals(
        "Dile Amispoza que llegó tarde.",
        Despertador("secretario", "Martín").revisar("Secretario Martín, Dile Amispoza que llegó tarde.")?.orden)

    @Test fun nombreDeDosPalabras() = assertEquals(
        "quién llamó",
        Despertador("secretaria", "María José").revisar("secretaria maría josé quién llamó")?.orden)

    @Test fun sinNombreConfiguradoNoEscucha() = assertNull(Despertador("secretaria", "").revisar("secretaria laura"))

    @Test fun sonido() {
        assertEquals("yesena", Despertador.sonido("Yeceña"))
        assertEquals("yanos", Despertador.sonido("Llanos"))
        assertEquals("ugo", Despertador.sonido("Hugo"))
    }

    // Vosk ya confirmó la llamada; Whisper transcribió la frase (a veces con el nombre mal).
    @Test fun ordenTrasVoskConNombreMalEntendido() = assertEquals(
        "llama a mi esposa", laura.ordenTrasLlamado("Secretaria Lara, llama a mi esposa"))

    @Test fun ordenTrasVoskConNombreBien() = assertEquals(
        "recuerda me llamar a Pedro", laura.ordenTrasLlamado("secretaria en la hora, recuerda me llamar a Pedro"))

    @Test fun ordenTrasVoskSoloLlamo() = assertEquals("", laura.ordenTrasLlamado("Secretaria Lara."))

    @Test fun ordenTrasVoskSinSecretariaEnElTexto() = assertEquals("", laura.ordenTrasLlamado("Gracias por ver el video"))
}
