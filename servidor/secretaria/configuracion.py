"""Configurar la secretaria POR VOZ (Héctor 15-dic, 7:51).

El cliente no marca casillas. Escribe «configurar» por WhatsApp (o toca "Configura tu secretaria" en
la app) y llama a su secretaria desde su celular. Ella se presenta y le ofrece, una por una, cada cosa
que sabe hacer: "Puedo recordarle sus llamadas 10 minutos antes por WhatsApp. ¿La activo?". El cliente
dice sí o no y queda guardado. Antes le pregunta cómo quiere que lo nombre (doctor o doctora según su
profesión y sexo, señor/señora/señorita o solo su nombre) y le lee el saludo para que lo apruebe.

Las emergencias no se pueden apagar: la secretaria lo explica, pero no lo pregunta.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from . import tratamiento
from .modelos import Ficha


@dataclass(frozen=True)
class Habilidad:
    clave: str
    oferta: str                       # cómo la ofrece la secretaria, en voz
    corto: str                        # cómo sale en el resumen por WhatsApp
    aplicar: Callable[[Ficha, bool], None] | None = None


def _marcar(clave: str):
    def f(ficha: Ficha, si: bool):
        ficha.habilidades[clave] = si
    return f


def _agendar(ficha: Ficha, si: bool):
    """Sí = agenda ella sola; no = cada cita o reunión se la consulta (hora, lugar y motivo). Siempre las toma."""
    ficha.agendar = "sola" if si else "consultar"
    ficha.habilidades["citas"] = True


def _al_instante(ficha: Ficha, si: bool):
    ficha.modo_aviso, ficha.aviso_voz = ("inmediato", True) if si else ("resumen", False)
    ficha.habilidades["aviso_inmediato"] = si


HABILIDADES: tuple[Habilidad, ...] = (
    Habilidad("recados", "Cuando alguien llame, puedo entregarle los recados que usted me deje para esa "
              "persona; la reconozco por su nombre y apellido, llame del número que llame.",
              "Entregar sus recados por nombre y apellido", _marcar("recados")),
    Habilidad("citas", "Yo voy a manejar su agenda: sus {citas}, sus compromisos y sus llamadas. Para eso "
              "necesito que usted me dé órdenes constantemente. Cuando alguien me pida {una_cita}, ¿me permite "
              "agendarla yo sola? Si me dice que no, se la consulto a usted para que me confirme la hora, el lugar "
              "y el motivo.", "Agendar {citas}", _agendar),
    Habilidad("aviso_inmediato", "Apenas alguien deja un mensaje, puedo mandárselo al instante por WhatsApp, "
              "con una nota de voz mía. Si no, se lo doy en el resumen de la noche.",
              "Avisarle al instante, con nota de voz", _al_instante),
    Habilidad("recordatorios", "Puedo recordarle por WhatsApp sus llamadas 10 minutos antes y sus compromisos "
              "una hora antes.",
              "Recordarle llamadas (10 min antes) y compromisos (1 hora antes)", _marcar("recordatorios")),
    Habilidad("agenda_manana", "Puedo mandarle cada mañana, a las 9 de la mañana, su agenda del día: sus "
              "compromisos y sus llamadas pendientes.",
              "Agenda del día a las 9 de la mañana", _marcar("agenda_manana")),
    Habilidad("resumen_noche", "Puedo mandarle cada noche, a las 8 de la noche, la relación de sus llamadas y "
              "los mensajes que le dejaron.",
              "Llamadas y mensajes del día a las 8 de la noche", _marcar("resumen_noche")),
)
# Héctor 15-dic: un ingeniero o un empresario no agenda citas, agenda reuniones.
REUNIONES = ("ingeniero", "arquitecto", "empresario", "contador")


def citas_o_reuniones(ficha: Ficha) -> str:
    return "reuniones" if ficha.rubro in REUNIONES else "citas"


def oferta(h: Habilidad, ficha: Ficha) -> str:
    from .modelos import una_cita
    return h.oferta.replace("{citas}", citas_o_reuniones(ficha)).replace("{una_cita}", una_cita(ficha))


def corto(h: Habilidad, ficha: Ficha) -> str:
    if h.clave == "citas":
        c = citas_o_reuniones(ficha)
        return (f"Manejo su agenda: agendo sus {c} yo sola" if ficha.agendar == "sola"
                else f"Manejo su agenda: cada una de sus {c} se la consulto antes de confirmarla")
    return h.corto.replace("{citas}", citas_o_reuniones(ficha))


def recordatorio_agenda(ficha: Ficha) -> str:
    """Héctor 22:20: ser REDUNDANTE. Se dice al final de la configuración y se repite en la bienvenida."""
    c = citas_o_reuniones(ficha)
    como = ("Las agendo yo sola y le aviso." if ficha.agendar == "sola" else
            f"Cada vez que alguien me pida {c[:-1] if c.endswith('s') else c}, se la consulto para que me confirme "
            "la hora, el lugar y el motivo.")
    return (f"Recuerde: yo manejo su agenda, sus {c}, compromisos y llamadas. {como} Para hacerlo bien necesito que "
            "me dé órdenes constantemente; durante el día le voy a preguntar por lo que esté pendiente, por nota de voz.")


EMERGENCIAS = ("Las emergencias siempre están activas: si alguien llama por algo grave, le aviso al instante "
               "por WhatsApp quién llama y por qué. No le paso la llamada; usted decide si la devuelve.")
POR_CLAVE = {h.clave: h for h in HABILIDADES}
MAX_SEGUNDOS = 600  # la llamada de configuración dura hasta 10 min y es lo único que no se cobra


def activar(ficha: Ficha, clave: str, si: bool) -> str:
    h = POR_CLAVE.get(clave)
    if not h:
        raise ValueError(f"No conozco esa habilidad. Hay: {', '.join(POR_CLAVE)}")
    h.aplicar(ficha, si)
    return f"{'✅' if ficha.activa(clave) else '❌'} {corto(h, ficha)}"


def elegir_trato(ficha: Ficha, *, profesion: str | None = None, genero: str | None = None,
                 tratamiento_elegido: str | None = None, nombre: str | None = None) -> str:
    """'Soy médica, dígame doctora' → profesión médico, género f, trato 'doctora'. Devuelve el saludo."""
    if genero in ("m", "f"):
        ficha.genero = genero
    if profesion is not None:
        tratamiento.aplicar(ficha, profesion=profesion)
    trato = (tratamiento_elegido or "").strip()
    if trato.lower() in ("titulo", "título", "profesion", "profesión"):   # "con mi profesión por delante"
        from .profesiones import perfil
        trato = ficha.profesion if (ficha.rubro == "otro" and ficha.profesion) else perfil(ficha.rubro).titulo(ficha.genero)
    return tratamiento.aplicar(ficha, tratamiento=trato or None, nombre=nombre)


def resumen(ficha: Ficha) -> str:
    lineas = ["🎙️ Su secretaria quedó así:", f"«{tratamiento.saludo(ficha)}»"]
    lineas += [f"{'✅' if ficha.activa(h.clave) else '❌'} {corto(h, ficha)}" for h in HABILIDADES]
    lineas.append("📅 " + recordatorio_agenda(ficha))
    lineas.append("🚨 Emergencias: siempre activas; le aviso al instante quién llama y por qué (no le paso la llamada).")
    lineas.append("Para cambiar algo, escriba «configurar» o llámeme y dígamelo.")
    return "\n".join(lineas)


def instrucciones_configuracion(ficha: Ficha) -> str:
    ofertas = "\n".join(f"   {i}. [{h.clave}] \"{oferta(h, ficha)}\"" for i, h in enumerate(HABILIDADES, 1))
    return f"""\
MODO CONFIGURACIÓN. Quien llama es TU JEFE y quiere configurarte por voz. Habla tranquila, una cosa a la vez,
y espera su respuesta antes de seguir. Frases cortas.

1. Preséntate: "Hola, soy su secretaria personal. Le haré unas preguntas cortas para configurarme."
   No hables de minutos ni de costos.
2. "Indique su profesión. Si no tiene, diga no tengo." Acepta CUALQUIER profesión (enfermera, nutricionista,
   geriatra...): "Perfecto, anotado". Luego su nombre y apellido, y repíteselos para confirmar.
   Luego: "¿Cómo quiere que se le denomine? Por ejemplo doctor, ingeniero, licenciada, señor, señora o solo
   su nombre." Acepta lo que diga. Llama a elegir_trato y LEE EN VOZ ALTA el saludo que te devuelve
   (solo el saludo, sin "¿me dice su nombre?"): "Así voy a contestar: ... ¿Le parece bien?".
3. Ofrece cada habilidad, EN ESTE ORDEN, una por una, y termina cada una con "¿La activo?":
{ofertas}
   Con su respuesta llama a activar_habilidad (clave, activar = sí o no) y sigue con la siguiente.
   Si duda, explícale en una frase para qué le sirve. Si dice "todas", actívalas todas.
   La de agenda es la MÁS importante: sé redundante. Si duda, explícale otra vez que tú manejas su agenda y
   que necesitas sus órdenes, y vuelve a preguntar: "¿Las agendo yo sola o se las consulto a usted?".
4. Cuéntale: "{EMERGENCIAS}" y repítele: "{recordatorio_agenda(ficha)}"
5. Pregúntale si quiere dejarte alguna indicación (una cita de alguien, un recado, un pendiente) y tómala
   con dar_ordenes. Repite hasta que diga que no.
6. Llama a terminar_configuracion, lee en voz alta lo que quedó activado y dile que también se lo mando
   por WhatsApp. Despídete y llama a colgar.
Si en medio te da una orden (un recado, un pendiente), tómala con dar_ordenes y vuelve donde estabas."""
