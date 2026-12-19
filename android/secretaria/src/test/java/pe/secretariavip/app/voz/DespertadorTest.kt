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

    // Héctor 19-dic: la clave es «secretaria»; el nombre es secundario.
    @Test fun otroNombreIgualLaDespierta() =
        assertEquals("Carmen ¿Quién me llamó hoy?", laura.revisar("secretaria Carmen ¿Quién me llamó hoy?")?.orden)

    @Test fun soloSecretariaConOrden() =
        assertEquals("quién llamó hoy?", laura.revisar("Secretaria, ¿quién llamó hoy?")?.orden)

    @Test fun hablarDeSuSecretariaNoLaDespierta() {
        assertNull(laura.revisar("Mi secretaria es muy buena"))
        assertNull(laura.revisar("Su secretaria me dijo que viniera"))
        assertNull(laura.revisar("Ya hablé con la secretaria"))
        assertNull(laura.revisar("La Secretaría de Salud mandó un oficio"))
    }

    @Test fun secretoNoEsSecretaria() = assertNull(laura.revisar("Secreto, no le digas a nadie"))

    @Test fun aVerSecretaria() = assertEquals("anota esto", laura.revisar("A ver, secretaria, anota esto")?.orden)

    @Test fun sinSecretariaNoLaDespierta() = assertNull(laura.revisar("Laura, ¿ya llegó la señora Carmen?"))

    @Test fun soloLaPalabra() = assertEquals("", laura.revisar("secretaria")?.orden)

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

    @Test fun sinNombreConfiguradoIgualEscucha() =
        assertEquals("laura anota", Despertador("secretaria", "").revisar("secretaria laura anota")?.orden)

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
