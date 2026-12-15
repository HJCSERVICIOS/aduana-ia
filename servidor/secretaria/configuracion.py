"""Configurar la secretaria POR VOZ (Héctor 15-dic, 7:51).

El cliente no marca casillas. Escribe «configurar» por WhatsApp (o toca "Configura tu secretaria" en
la app) y llama a su secretaria desde su celular. Ella se presenta y le ofrece, una por una, cada cosa
que sabe hacer: "Activo la función para recordarle sus llamadas 10 minutos antes. ¿Está de acuerdo?". El cliente
dice sí o no y queda guardado. Antes le pregunta cómo quiere que lo nombre (doctor o doctora según su
profesión y sexo, señor/señora/señorita o solo su nombre) y le lee el saludo para que lo apruebe.

Las emergencias no se pueden apagar: la secretaria lo explica, pero no lo pregunta.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from . import tratamiento
from .modelos import Ficha
from .asistente import PREGUNTA as PREGUNTA_ASISTENTE, g, su_secretaria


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


# Héctor 15-dic 22:45: nunca "¿puedo…?". Se AFIRMA ("Activo la función para…") y se pide su acuerdo.
HABILIDADES: tuple[Habilidad, ...] = (
    Habilidad("recados", "Activo la función para entregarle los recados que usted me deje a quien llame; "
              "la reconozco por su nombre y apellido, llame del número que llame.",
              "Entregar sus recados por nombre y apellido", _marcar("recados")),
    Habilidad("citas", "Yo voy a manejar su agenda: sus {citas}, sus compromisos y sus llamadas. Para eso "
              "necesito que usted me dé órdenes constantemente. Cuando alguien me pida {una_cita}, ¿me permite "
              "agendarla yo {sola}? Si me dice que no, se la consulto a usted para que me confirme la hora, el lugar "
              "y el motivo.", "Agendar {citas}", _agendar),
    Habilidad("enviar_mensajes", "Activo la función para enviar, por orden suya, mensajes a sus contactos: a sus "
              "{clientes}, a las personas que {lo} llaman por trabajo y también a sus amistades y su familia. Por "
              "ejemplo, si un amigo {lo} llama para la pichanga de mañana, yo le pregunto a usted qué le digo y se lo "
              "hago llegar.",
              "Enviar mensajes por orden suya a clientes, amistades y familia", _marcar("enviar_mensajes")),
    Habilidad("filtro", "Activo la función de cortar las llamadas grabadas y los robots de cobranza y de ventas, "
              "que solo le quitan tiempo.",
              "Cortar robots y llamadas grabadas", _marcar("filtro")),
    Habilidad("bancos", "Activo la función para atender las llamadas de bancos y financieras: les pregunto para qué "
              "llaman y se lo cuento en su resumen. Si llaman varias veces, le pregunto a usted qué les digo.",
              "Atender llamadas de bancos", _marcar("bancos")),
    Habilidad("seguros", "Activo la función para atender las llamadas de seguros, de la misma manera.",
              "Atender llamadas de seguros", _marcar("seguros")),
    Habilidad("empresas", "Activo la función para atender las llamadas de otras empresas o personas que {lo} buscan "
              "por negocios, y contarle para qué llamaron.",
              "Atender llamadas de empresas o personas", _marcar("empresas")),
    Habilidad("pagos", "Yo soy su {recordatoria}: conmigo va a hablar más que con {su_pareja}. Activo la función "
              "para recordarle sus pagos de cada mes, un día antes, en la mañana: teléfono, internet, luz, pensión "
              "de sus hijos o cualquier otra actividad o compromiso que usted desee recordar.",
              "Recordarle sus pagos de cada mes", _marcar("pagos")),
    Habilidad("cumpleanos", "Activo la función para recordarle los cumpleaños de sus familiares y amigos, un día "
              "antes y el mismo día. De a pocos le iré pidiendo las fechas.",
              "Recordarle cumpleaños de familia y amigos", _marcar("cumpleanos")),
    Habilidad("responder_al_toque", "Activo la función para que, ni bien alguien deja un mensaje, yo pueda "
              "responderle con una nota de voz mía o un mensaje escrito por WhatsApp. Si es no, solo le doy el "
              "mensaje a usted para que me ordene qué debo responderle.",
              "Responder al toque a quien deja un mensaje", _marcar("responder_al_toque")),
    Habilidad("aviso_inmediato", "Activo la función para mandarle por WhatsApp, apenas alguien deje un mensaje, "
              "una nota de voz mía con el mensaje. Si no, se lo doy en el resumen de la noche.",
              "Avisarle al instante, con nota de voz", _al_instante),
    Habilidad("recordatorios", "Activo la función para recordarle por WhatsApp sus llamadas 10 minutos antes y "
              "sus compromisos una hora antes.",
              "Recordarle llamadas (10 min antes) y compromisos (1 hora antes)", _marcar("recordatorios")),
    Habilidad("agenda_manana", "Activo la función para mandarle cada mañana, a las {hora_agenda}, su agenda del "
              "día: sus compromisos y sus llamadas pendientes.",
              "Agenda del día a las {hora_agenda}", _marcar("agenda_manana")),
    Habilidad("resumen_noche", "Activo la función para mandarle cada noche, a las {hora_resumen}, la relación de "
              "sus llamadas y los mensajes que le dejaron.",
              "Llamadas y mensajes del día a las {hora_resumen}", _marcar("resumen_noche")),
)
CON_HORA = {"agenda_manana": "hora_agenda", "resumen_noche": "hora_resumen"}   # si dice no, se le ofrece otra hora


def decir_hhmm(hhmm: str) -> str:
    from datetime import datetime
    from .agenda import decir_reloj
    return decir_reloj(datetime.strptime(hhmm, "%H:%M"))


def leer_hora(texto: str) -> str:
    """'a las 6 de la tarde' → '18:00'; 'a las 11 de la noche' → '23:00'; '7:30 am' → '07:30'; '' si no hay."""
    import re
    t = (texto or "").lower()
    m = re.search(r"(\d{1,2})(?:[:.](\d{2}))?\s*(?:y\s+(media))?\s*(de la mañana|de la manana|am|a\.m\.|"
                  r"de la tarde|de la noche|pm|p\.m\.|del mediod[ií]a)?", t)
    if not m:
        return ""
    h, mi = int(m.group(1)), int(m.group(2) or (30 if m.group(3) else 0))
    parte = m.group(4) or ""
    if parte and ("tarde" in parte or "noche" in parte or "pm" in parte or "p.m" in parte) and h < 12:
        h += 12
    if h > 23 or mi > 59:
        return ""
    return f"{h:02d}:{mi:02d}"


# Héctor 15-dic: un ingeniero o un empresario no agenda citas, agenda reuniones.
REUNIONES = ("ingeniero", "arquitecto", "empresario", "contador")


def citas_o_reuniones(ficha: Ficha) -> str:
    return "reuniones" if ficha.rubro in REUNIONES else "citas"


def _llenar(texto: str, ficha: Ficha) -> str:
    from .modelos import una_cita
    clientes = "pacientes" if ficha.rubro in ("medico", "psicologo", "odontologo") else "clientes"
    return (texto.replace("{citas}", citas_o_reuniones(ficha)).replace("{una_cita}", una_cita(ficha))
            .replace("{clientes}", clientes).replace("{hora_agenda}", decir_hhmm(ficha.hora_agenda))
            .replace("{hora_resumen}", decir_hhmm(ficha.hora_resumen))
            .replace("{su_pareja}", "su esposo" if ficha.genero == "f" else "su esposa")
            .replace("{lo}", "la" if ficha.genero == "f" else "lo")
            .replace("{sola}", g(ficha, "sola", "solo"))
            .replace("{recordatoria}", g(ficha, "recordatoria viva", "recordatorio vivo")))


def oferta(h: Habilidad, ficha: Ficha) -> str:
    return _llenar(h.oferta, ficha)


def corto(h: Habilidad, ficha: Ficha) -> str:
    if h.clave == "citas":
        c = citas_o_reuniones(ficha)
        return (f"Manejo su agenda: agendo sus {c} yo {g(ficha, 'sola', 'solo')}" if ficha.agendar == "sola"
                else f"Manejo su agenda: cada una de sus {c} se la consulto antes de confirmarla")
    return _llenar(h.corto, ficha)


def recordatorio_agenda(ficha: Ficha) -> str:
    """Héctor 22:20: ser REDUNDANTE. Se dice al final de la configuración y se repite en la bienvenida."""
    c = citas_o_reuniones(ficha)
    from .modelos import una_cita
    como = (f"Las agendo yo {g(ficha, 'sola', 'solo')} y le aviso." if ficha.agendar == "sola" else
            f"Cada vez que alguien me pida {una_cita(ficha)}, se la consulto para que me confirme "
            "la hora, el lugar y el motivo.")
    return (f"Recuerde: yo manejo su agenda, sus {c}, compromisos y llamadas. {como} Para hacerlo bien necesito que "
            "me dé órdenes constantemente; durante el día le voy a preguntar por lo que esté pendiente, por nota de voz.")


EMERGENCIAS = ("Las emergencias siempre están activas: si alguien llama por algo grave, le aviso al instante "
               "por WhatsApp quién llama y por qué. No le paso la llamada; usted decide si la devuelve.")
POR_CLAVE = {h.clave: h for h in HABILIDADES}
MAX_SEGUNDOS = 600  # la llamada de configuración dura hasta 10 min y es lo único que no se cobra


def activar(ficha: Ficha, clave: str, si: bool, hora: str = "") -> str:
    h = POR_CLAVE.get(clave)
    if not h:
        raise ValueError(f"No conozco esa habilidad. Hay: {', '.join(POR_CLAVE)}")
    if hora and clave in CON_HORA:      # "no a las 9: mándemela a las 7" = activa, a otra hora
        hhmm = leer_hora(hora) if not hora[:2].isdigit() or ":" not in hora else hora
        if not hhmm:
            raise ValueError("No entendí la hora. Ejemplo: «a las 7 de la mañana»")
        setattr(ficha, CON_HORA[clave], hhmm)
        si = True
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
    lineas = [f"🎙️ {su_secretaria(ficha).capitalize()} quedó así:", f"«{tratamiento.saludo(ficha)}»"]
    lineas += [f"{'✅' if ficha.activa(h.clave) else '❌'} {corto(h, ficha)}" for h in HABILIDADES]
    lineas.append("📅 " + recordatorio_agenda(ficha))
    lineas.append("🚨 Emergencias: siempre activas; le aviso al instante quién llama y por qué (no le paso la llamada).")
    lineas.append("Para cambiar algo, escriba «configurar» o llámeme y dígamelo.")
    return "\n".join(lineas)


from .pagos_mes import COMUNES as COMUNES_PAGOS  # noqa: E402


def anotar_pago(ficha: Ficha, dia: int, texto: str, solo: bool = False) -> str:
    dia = int(dia)
    if dia == 0:            # no recuerda la fecha: se le pide otra vez mañana (Héctor 22:51)
        from .pagos_mes import COMUNES
        clave = next((c for c, _, hacer in COMUNES if hacer == texto.strip() or c in texto.lower()), "")
        if clave and clave not in ficha.pagos_sin_fecha:
            ficha.pagos_sin_fecha.append(clave)
        ficha.habilidades["pagos"] = True
        return f"❓ {texto.strip()}: mañana le pido la fecha"
    if not 1 <= dia <= 31 or not texto.strip():
        raise ValueError("Necesito el día (1 a 31) y qué hay que pagar")
    nuevo = {"dia": dia, "texto": texto.strip(), **({"solo": True} if solo else {})}
    ficha.pagos_mes = [p for p in ficha.pagos_mes if p.get("texto") != texto.strip()] + [nuevo]
    ficha.habilidades["pagos"] = True
    cuando = "ese día en la mañana" if solo else "un día antes, en la mañana"
    return f"💳 El {dia} de cada mes: {texto.strip()} (se lo recuerdo {cuando})"


def instrucciones_configuracion(ficha: Ficha) -> str:
    ofertas = "\n".join(f"   {i}. [{h.clave}] \"{oferta(h, ficha)}\"" for i, h in enumerate(HABILIDADES, 1))
    return f"""\
MODO CONFIGURACIÓN. Quien llama es TU JEFE y quiere configurarte por voz. Habla tranquila, una cosa a la vez,
y espera su respuesta antes de seguir. Frases cortas.

1. Preséntate: "Hola, soy su secretaria personal. Le haré unas preguntas cortas para configurarme."
   No hables de minutos ni de costos.
   Apenas confirmes su nombre, pregúntale: "{PREGUNTA_ASISTENTE}" Llama a elegir_asistente (mujer u hombre).
   Si elige hombre, dile: "Listo. Desde la próxima llamada le contesta su secretario, con voz de hombre." y
   desde ahí habla de ti en masculino ("yo solo", "su secretario").
2. "Indique su profesión. Si no tiene, diga no tengo." Acepta CUALQUIER profesión (enfermera, nutricionista,
   geriatra...): "Perfecto, anotado". Luego su nombre y apellido, y repíteselos para confirmar.
   Luego: "¿Cómo quiere que se le denomine? Por ejemplo doctor, ingeniero, licenciada, señor, señora o solo
   su nombre." Acepta lo que diga. Llama a elegir_trato y LEE EN VOZ ALTA el saludo que te devuelve
   (solo el saludo, sin "¿me dice su nombre?"): "Así voy a contestar: ... ¿Le parece bien?".
3. Presenta cada función, EN ESTE ORDEN, una por una, AFIRMANDO (nunca "¿puedo…?") y termina cada una con
   "¿Está de acuerdo?":
{ofertas}
   Con su respuesta llama a activar_habilidad (clave, activar = sí o no) y sigue con la siguiente.
   Si dice que no a la agenda de la mañana o al resumen de la noche, ofrécele otra hora ("¿A qué hora prefiere?
   Por ejemplo a las 6 de la tarde o a las 11 de la noche") y llama a activar_habilidad con esa hora.
   Si duda, explícale en una frase para qué le sirve. Si dice "todas", actívalas todas.
   La de agenda es la MÁS importante: sé redundante. Si duda, explícale otra vez que tú manejas su agenda y
   que necesitas sus órdenes, y vuelve a preguntar: "¿Las agendo yo {g(ficha, 'sola', 'solo')} o se las consulto a usted?".
   Si activó "pagos", recorre UNO POR UNO: {", ".join(x[1] for x in COMUNES_PAGOS)}: "¿Le recuerdo {{el pago}}?
   ¿Qué día del mes lo paga?". Con cada sí y su día llama a anotar_pago (dia, texto). Si no recuerda la fecha,
   llama a anotar_pago con dia 0 y dile "mañana le recuerdo que me dé la fecha". Luego pregunta: "¿Qué otros
   pagos desea que le recuerde y en qué fecha los paga? Se los recuerdo un día antes." Dile que el sueldo de su secretaria (o secretario) se lo recuerdas tú, unos días antes.
   Si activó "cumpleanos", pídele uno o dos ("¿Me dice el cumpleaños de algún familiar? Por ejemplo, el de su
   mamá") y anótalos con anotar_cumpleanos; dile que de a pocos le irás pidiendo más.
4. Cuéntale: "{EMERGENCIAS}" y repítele: "{recordatorio_agenda(ficha)}"
5. Pregúntale si quiere dejarte alguna indicación (una cita de alguien, un recado, un pendiente) y tómala
   con dar_ordenes. Repite hasta que diga que no.
6. Llama a terminar_configuracion, lee en voz alta lo que quedó activado y dile que también se lo mando
   por WhatsApp. Despídete y llama a colgar.
Si en medio te da una orden (un recado, un pendiente), tómala con dar_ordenes y vuelve donde estabas."""
