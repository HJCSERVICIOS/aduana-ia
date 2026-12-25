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
from . import asistente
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


# Guion aprobado por Héctor (16-dic 03:58, «Guion de configuración de Secretaria VIP (corregido).docx»).
# Cada función se presenta con su pregunta y sus opciones; responder() interpreta lo que contestó.
HABILIDADES: tuple[Habilidad, ...] = (
    Habilidad("recados", "Tengo una función muy útil: puedo reconocer a sus contactos por su nombre y apellido. Por "
              "ejemplo, si me pide que cuando llame María Carmen, {ejemplo_recado}. ¿Le parece bien si activamos esto?",
              "Recados por nombre y apellido", _marcar("recados")),
    Habilidad("citas", "Me encargaré de organizar su agenda: sus {citas} y sus llamadas. Para hacerlo de la mejor "
              "manera, necesito saber cómo prefiere trabajar: cuando alguien pida {una_cita}, ¿le parece bien que la "
              "reserve automáticamente, o prefiere que yo se la consulte antes para que usted apruebe la hora y el "
              "lugar?", "Agendar {citas}", _agendar),
    Habilidad("horario", "Por defecto, atenderé sus llamadas en horario laboral (de 8 AM a 6 PM). Fuera de ese "
              "horario, o si usted me dice 'estoy de vacaciones', enviaré a todos al buzón de voz con un mensaje de que "
              "no está disponible, excepto las emergencias. ¿Le parece bien este horario o desea ajustarlo?",
              "Atender de {horario}; fuera de ese horario o de vacaciones, buzón (tomo el recado y se lo agendo)",
              _marcar("horario")),
    Habilidad("enviar_mensajes", "También puedo ayudarle con sus contactos personales. Por ejemplo, si {un_amigo} "
              "{lo} llama para {la_pichanga} de mañana, yo anoto el mensaje, le pregunto a usted qué quiere "
              "responderle y yo {misma} se lo hago saber. ¿Está de acuerdo?",
              "Mensajes a sus contactos personales", _marcar("enviar_mensajes")),
    Habilidad("leer_documentos", "Activo la función para leer las fotos de sus recetas, facturas y citaciones que "
              "me mande por WhatsApp: yo las anoto en su agenda y le recuerdo sus pagos un día antes. La foto no la "
              "guardo: apenas la leo, la borro. ¿Está de acuerdo?",
              "Leer las fotos de sus recetas, facturas y citaciones y anotarlas", _marcar("leer_documentos")),
    Habilidad("filtro", "Para evitar interrupciones, puedo bloquear las llamadas de bots de cobranza, call centers, "
              "spam y ventas. Cuando detecte una, ¿le parece bien que cuelgue automáticamente o prefiere que la mande "
              "al buzón de voz?", "Bloquear bots de cobranza, call centers, spam y ventas", _marcar("filtro")),
    Habilidad("bancos", "También puedo gestionar las llamadas de bancos y financieras. Cuando llamen ofreciendo "
              "créditos o tarjetas, ¿prefiere que les indague el motivo para incluirlo en su resumen, o que las corte "
              "y desvíe directamente?", "Atender bancos y financieras (el motivo va a su resumen)", _marcar("bancos")),
    Habilidad("seguros", "También recibo llamadas de compañías de seguros. ¿Desea que aplique la misma regla que "
              "definimos para los bancos, es decir, preguntarles el motivo para su resumen o desviarlas directamente?",
              "Atender compañías de seguros (el motivo va a su resumen)", _marcar("seguros")),
    Habilidad("empresas", "También atenderé las llamadas de {otras_empresas} que {lo} busquen por negocios. Les "
              "consultaré el motivo de su llamada y se lo informaré en su resumen. ¿Le parece bien esta configuración?",
              "Atender {otras_empresas}", _marcar("empresas")),
    Habilidad("responder_al_toque", "Cuando alguien deje un mensaje, puedo responderle de inmediato por WhatsApp con "
              "un texto de confirmación. O, si prefiere tener el control total, solo le reenvío el mensaje a usted y "
              "espero sus instrucciones para contestar. ¿Cuál prefiere?",
              "Responder de inmediato a quien deja un mensaje", _marcar("responder_al_toque")),
    Habilidad("aviso_inmediato", "Para mantener{lo} al tanto, cuando alguien deje un mensaje, puedo mandarle un "
              "audio rapidito por WhatsApp contándole de qué se trata. O, si prefiere, lo guardo todo junto para el "
              "resumen de la noche. ¿Cómo lo prefiere?", "Avisarle al instante, con audio", _al_instante),
    Habilidad("recordatorios", "Para ayudarle a organizarse, le puedo mandar un aviso por WhatsApp {min_llamada} "
              "antes de sus llamadas y {min_compromiso} antes de sus {citas}, así tiene tiempo de prepararse. ¿Le "
              "parece bien o prefiere que le avise con otros tiempos?",
              "Avisos {min_llamada} antes de sus llamadas y {min_compromiso} antes de sus {citas}",
              _marcar("recordatorios")),
    Habilidad("agenda_manana", "Para ayudarle a empezar el día con todo claro, le puedo mandar cada mañana su agenda "
              "con sus {citas} y llamadas pendientes. Normalmente lo hago a las 9, pero si prefiere a las 7 u 8 de la "
              "mañana, solo dígamelo. ¿A qué hora le queda mejor?", "Agenda del día a las {hora_agenda}",
              _marcar("agenda_manana")),
    Habilidad("resumen_noche", "Para que pueda cerrar su día con tranquilidad, puedo enviarle un resumen de todas las "
              "llamadas atendidas y mensajes recibidos. Por defecto lo programo a las 8 de la noche, pero puedo "
              "ajustarlo a las 6 de la tarde o a las 11 de la noche. ¿A qué hora prefiere recibir este cierre de día?",
              "Resumen de llamadas y mensajes a las {hora_resumen}", _marcar("resumen_noche")),
    Habilidad("pagos", "Yo soy su {recordatoria}: conmigo va a hablar más que con {su_pareja}. Me convertiré en su "
              "memoria externa, {esa} asistente que nunca olvida nada. Puedo recordarle un día antes todos sus pagos "
              "mensuales: servicios básicos, pensiones, colegios, e incluso fechas importantes como cumpleaños. "
              "Tenemos una lista de unos 40 recordatorios comunes. ¿Prefiere que los configuremos ahora mismo, o "
              "prefiere que se los vaya preguntando de a 3 o 4 cada mañana hasta completar la lista?",
              "Recordarle sus pagos y fechas importantes, un día antes", _marcar("pagos")),
    Habilidad("cumpleanos", "Activo la función para recordarle los cumpleaños de sus familiares y amigos, un día "
              "antes y el mismo día. De a pocos le iré pidiendo las fechas.",
              "Recordarle cumpleaños de familia y amigos", _marcar("cumpleanos")),
)
# Las que se preguntan en el paso 3; pagos y cumpleaños tienen su propia conversación (paso 4).
PASO3: tuple[Habilidad, ...] = tuple(h for h in HABILIDADES if h.clave not in ("pagos", "cumpleanos"))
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


def citas_o_reuniones(ficha: Ficha) -> str:
    """Según el rubro (guion): citas, sesiones, reuniones, pedidos, compromisos."""
    from .guion import vocab
    return vocab(ficha).compromisos


def _min(m: int) -> str:
    if m % 60 == 0:
        return "una hora" if m == 60 else f"{m // 60} horas"
    return "media hora" if m == 30 else f"{m} minutos"


def _llenar(texto: str, ficha: Ficha) -> str:
    from .guion import vocab
    from .modelos import una_cita
    v = vocab(ficha)
    f = ficha.genero == "f"
    return (texto.replace("{citas}", v.compromisos).replace("{una_cita}", una_cita(ficha))
            .replace("{clientes}", v.contactos).replace("{hora_agenda}", decir_hhmm(ficha.hora_agenda))
            .replace("{hora_resumen}", decir_hhmm(ficha.hora_resumen))
            .replace("{ejemplo_recado}", v.ejemplo_recado).replace("{otras_empresas}", v.otras_empresas)
            .replace("{su_pareja}", "su esposo" if f else "su esposa")
            .replace("{un_amigo}", "una amiga" if f else "un amigo")
            .replace("{la_pichanga}", "el vóley" if f else "la pichanga")
            .replace("{lo}", "la" if f else "lo")
            .replace("{horario}", decir_horario(ficha))
            .replace("{min_llamada}", _min(int(ficha.aviso_minutos.get("llamar", 10))))
            .replace("{min_compromiso}", _min(int(ficha.aviso_minutos.get("compromiso", 60))))
            .replace("{sola}", g(ficha, "sola", "solo")).replace("{misma}", g(ficha, "misma", "mismo"))
            .replace("{esa}", g(ficha, "esa", "ese"))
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
    return (f"Como recordatorio, yo gestiono su agenda, sus {c} y sus llamadas. {como} Para hacerlo perfecto, "
            "mantengamos la comunicación fluida: durante el día le consultaré lo pendiente, preferiblemente por nota "
            "de voz, para que sea más rápido.")


EMERGENCIAS = ("Para su tranquilidad, el filtro de emergencias siempre está activo. Si detecto una llamada grave, le "
               "hago sonar un timbre a su celular y le mando por WhatsApp el número, el nombre de quien llama y cuál "
               "es la emergencia. No le paso la llamada: si usted desea, la devuelve; si no, queda registrada en su "
               "archivo.")
# Héctor 16-dic 04:08, al final del paso 5, antes de despedirse
CONTROL = ("Recuerde que usted tiene el control total. Si en el futuro desea cambiar algo, solo tiene que decirme por "
           "WhatsApp o por voz: 'Cambia la regla de los bancos' o 'Borra el recordatorio del gimnasio', y lo "
           "actualizaré al instante.")


def cierre(ficha: Ficha) -> str:
    """Lo último que dice la secretaria al terminar la configuración (va en la respuesta de terminar_configuracion
    para que no se lo salte: en la prueba del 20-dic Gemini se saltó el control y la privacidad)."""
    lista = g(ficha, "lista", "listo")
    return (f"{CONTROL} {privacidad(ficha)} Perfecto. Le acabo de enviar un resumen de toda esta configuración a su "
            f"WhatsApp. ¡Su asistente virtual está {lista}! Que tenga un excelente día.")


def privacidad(ficha: Ficha) -> str:
    from .guion import vocab
    quienes = "pacientes, clientes" if vocab(ficha).contactos == "pacientes" else "clientes, contactos"
    return (f"Como último detalle, le confirmo que toda la información de sus {quienes} y finanzas se maneja con "
            "total confidencialidad y seguridad. Su privacidad es mi prioridad.")


def decir_horario(ficha: Ficha) -> str:
    try:
        ini, fin = ficha.horario_atencion.split("-")
        return f"{decir_hhmm(ini.strip())} a {decir_hhmm(fin.strip())}"
    except ValueError:
        return "8 de la mañana a 6 de la tarde"


POR_CLAVE = {h.clave: h for h in HABILIDADES}
MAX_SEGUNDOS = 1200  # tope de seguridad 20 min (Héctor 19-dic: una simple dura ~11 min; termina al acabar el guion) y es lo único que no se cobra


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
    if ficha.activa("filtro"):
        lineas.append("🤖 Bots y llamadas grabadas: " + ("al buzón de voz" if ficha.robots == "buzon" else "las cuelgo"))
    if ficha.activa("recados"):
        lineas.append("📝 Recados: " + ("se los envío de inmediato por WhatsApp" if ficha.recados_whatsapp
                                       else "se los doy cuando llamen"))
    lineas.append("📅 " + recordatorio_agenda(ficha))
    lineas.append("🚨 Emergencias: siempre activas; le suena el celular y le mando el número, el nombre y la emergencia "
                  "(no le paso la llamada).")
    lineas.append("Para cambiar algo, escriba «configurar» o llámeme y dígamelo.")
    return "\n".join(lineas)




def anotar_pago(ficha: Ficha, dia: int, texto: str, solo: bool = False, mes: int = 0) -> str:
    """Un recordatorio de pago: cada mes (mes=0) o cada año (mes=1..12). dia=0: no recuerda la fecha."""
    from .recordatorios import ITEMS
    dia, mes = int(dia), int(mes or 0)
    t = texto.strip()
    item = next((i for i in ITEMS if i.hacer == t or i.clave == t.lower()), None)
    if dia == 0:            # no recuerda la fecha: se le pide otra vez mañana (Héctor 22:51)
        clave = item.clave if item else next((i.clave for i in ITEMS if i.clave in t.lower()), "")
        if clave and clave not in ficha.pagos_sin_fecha:
            ficha.pagos_sin_fecha.append(clave)
        ficha.habilidades["pagos"] = True
        return f"❓ {t}: mañana le pido la fecha"
    if not 1 <= dia <= 31 or not t or not 0 <= mes <= 12:
        raise ValueError("Necesito el día (1 a 31) y qué hay que pagar")
    nuevo = {"dia": dia, "texto": item.hacer if item else t, **({"solo": True} if solo else {})}
    if item:
        nuevo["clave"] = item.clave
    if mes:
        nuevo.update({"mes": mes, "cada": 12})
    ficha.pagos_mes = [p for p in ficha.pagos_mes if p.get("texto") != nuevo["texto"]] + [nuevo]
    ficha.habilidades["pagos"] = True
    cuando = "ese día en la mañana" if solo else "un día antes, en la mañana"
    from .recordatorios import _MES_NOMBRE
    fecha = f"El {dia} de {_MES_NOMBRE[mes]}, cada año" if mes else f"El {dia} de cada mes"
    return f"💳 {fecha}: {nuevo['texto']} (se lo recuerdo {cuando})"


def _ll(t: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFD", (t or "").lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def _si_no(t: str) -> bool | None:
    import re
    if re.match(r"^\s*(no|nada|tampoco|negativo|mejor no|desactiva)\b", t):
        return False
    if re.match(r"^\s*(si|claro|dale|ya|ok|okey|bueno|perfecto|de acuerdo|esta bien|me parece bien|correcto|"
                r"genial|excelente|por supuesto|activala|activalo|afirmativo|bien)\b", t):
        return True
    return None


def responder(ficha: Ficha, clave: str, texto: str) -> str | None:
    """Interpreta lo que contestó a una función del guion y la deja configurada. Devuelve lo que ella dice
    (confirmación corta) o None si no se entendió. Rápido y sin IA (Héctor: velocidad)."""
    import re
    t = _ll(texto)
    sn = _si_no(t)
    if clave == "recados":
        if sn is None:
            return None
        ficha.habilidades["recados"] = sn
        return "Genial." if sn else "Entendido, no la activo."
    if clave == "citas":
        if re.search(r"consult|aprueb|pregunt|avis|segunda|antes", t):
            _agendar(ficha, False)
            return "Perfecto: antes de confirmar cada una se la consulto, para que apruebe la hora y el lugar."
        if re.search(r"automat|reserv|sola|solo|usted misma|tu misma|agend|primera", t) or sn:
            _agendar(ficha, True)
            return "Perfecto: las reservo yo y le aviso."
        return None
    if clave == "recados_modo":
        if re.search(r"whatsapp|ahora|inmediat|mande|envie|de una|al toque", t):
            ficha.recados_whatsapp = True
            return "Perfecto: se los envío de inmediato por WhatsApp."
        if re.search(r"llame|espere|cuando|telefono", t):
            ficha.recados_whatsapp = False
            return "Perfecto: se los doy cuando llamen."
        return None
    if clave == "pagos_modo":     # «¿ahora o de a pocos cada mañana?» (20-dic: por voz no se guardaba)
        if re.search(r"poco|cada manana|de a 3|de a tres|despues|otro dia|mas adelante|mananas", t):
            ficha.modo_recordatorios = "pocos"
            return "Entendido: cada mañana le pregunto tres o cuatro."
        if re.search(r"ahora|ya|de una|configuremos|uno por uno", t) or sn:
            ficha.modo_recordatorios = "ahora"
            return "Perfecto, vamos ahora."
        if sn is False:
            ficha.habilidades["pagos"] = False
            return "Entendido, no le recuerdo pagos."
        return None
    if clave in ("vehiculo", "hijos", "independiente"):     # triaje de recordatorios
        if sn is None and re.search(r"\b(tengo|trabajo|soy|tenemos|independiente|empresa)\b", t):
            sn = True
        if sn is None:
            return None
        ficha.perfil[clave] = sn
        return "Anotado."
    if clave == "horario":
        if re.search(r"todo el dia|siempre|24 horas|a toda hora|no quiero horario|sin horario", t) or \
                (sn is False and not re.search(r"\d", t)):
            ficha.habilidades["horario"] = False
            return "Entendido: atiendo sus llamadas a cualquier hora."
        rango = leer_rango(t)
        if rango:
            ficha.horario_atencion = rango
            ficha.habilidades["horario"] = True
            return f"Listo: atiendo de {decir_horario(ficha)}."
        if sn or re.search(r"asi esta bien|esta bien|de acuerdo|ese horario", t):
            ficha.habilidades["horario"] = True
            return f"Perfecto: de {decir_horario(ficha)}."
        return None
    if clave == "filtro":
        if re.search(r"buzon", t):
            ficha.habilidades["filtro"], ficha.robots = True, "buzon"
            return "Listo: los mando al buzón de voz."
        if re.search(r"no (las )?bloque|dejal|no las cuelgue|no quiero|^no\b", t):
            ficha.habilidades["filtro"] = False
            return "Entendido: no las bloqueo."
        if re.search(r"cuelg|colg|automat|corta|bloque", t) or sn:
            ficha.habilidades["filtro"], ficha.robots = True, "colgar"
            return "Listo: las cuelgo automáticamente."
        return None
    if clave in ("bancos", "seguros"):
        if clave == "seguros" and re.search(r"misma|igual|lo mismo", t):
            ficha.habilidades["seguros"] = ficha.activa("bancos")
            return "Listo, la misma regla."
        if re.search(r"cort|desv|bloque|no los atiend|no las atiend", t):
            ficha.habilidades[clave] = False
            return "Listo: las corto."
        if re.search(r"indag|motivo|pregunt|resumen|atiend|primera", t) or (sn and clave == "bancos"):
            ficha.habilidades[clave] = True
            return "Listo: les pregunto el motivo y se lo pongo en su resumen."
        if clave == "seguros" and sn is not None:     # «¿la misma regla?» sí / no
            ficha.habilidades["seguros"] = ficha.activa("bancos") if sn else not ficha.activa("bancos")
            return "Listo."
        if sn is False:
            ficha.habilidades[clave] = False
            return "Listo: las corto."
        return None
    if clave == "responder_al_toque":
        if re.search(r"control|reenv|instruc|espere|segunda|yo le digo|yo decido", t) or sn is False:
            ficha.habilidades[clave] = False
            return "Perfecto: le reenvío el mensaje y espero sus instrucciones."
        if re.search(r"inmediat|respond|confirm|primera|al toque", t) or sn:
            ficha.habilidades[clave] = True
            return "Perfecto: les respondo de inmediato con un texto de confirmación."
        return None
    if clave == "aviso_inmediato":
        if re.search(r"resumen|junto|noche|segunda", t) or sn is False:
            _al_instante(ficha, False)
            return "Perfecto: todo junto en el resumen de la noche."
        if re.search(r"audio|instante|rapid|primera|al toque|de una", t) or sn:
            _al_instante(ficha, True)
            return "Perfecto: le mando un audio apenas alguien deje un mensaje."
        return None
    if clave == "recordatorios":
        if sn is False and not re.search(r"\d|media hora|minuto|hora", t):
            ficha.habilidades[clave] = False
            return "Entendido, no le mando esos avisos."
        cambios = []
        m = re.search(r"(\d{1,3})\s*min", t)
        if m:
            ficha.aviso_minutos["llamar"] = int(m.group(1))
            cambios.append(f"{_min(int(m.group(1)))} antes de sus llamadas")
        if re.search(r"media hora", t):
            ficha.aviso_minutos["compromiso"] = 30
            cambios.append("media hora antes de sus compromisos")
        m = re.search(r"(\d|una|dos|tres)\s*horas?", t)
        if m:
            n = {"una": 1, "dos": 2, "tres": 3}.get(m.group(1)) or int(m.group(1))
            ficha.aviso_minutos["compromiso"] = 60 * n
            cambios.append(f"{_min(60 * n)} antes de sus compromisos")
        if cambios or sn:
            ficha.habilidades[clave] = True
            return ("Listo: le aviso " + " y ".join(cambios) + ".") if cambios else "Perfecto."
        return None
    if clave in CON_HORA:
        if re.search(r"\b(no|ninguna|no quiero|no me mande|no lo quiero|nada)\b", t) and not re.search(r"\d", t):
            ficha.habilidades[clave] = False
            return "Entendido, no se lo mando."
        palabras = {"siete": 7, "ocho": 8, "nueve": 9, "seis": 6, "diez": 10, "once": 11, "doce": 12, "cinco": 5}
        for w, n in palabras.items():
            t = re.sub(rf"\b{w}\b", str(n), t)
        hhmm = leer_hora(t)
        if hhmm and clave == "resumen_noche":
            h = int(hhmm[:2])
            if h < 12 and not re.search(r"manana|am\b", t):
                hhmm = f"{h + 12:02d}{hhmm[2:]}"
        if not hhmm and (sn or re.search(r"normal|asi esta bien|esa hora|como dice|por defecto", t)):
            hhmm = getattr(ficha, CON_HORA[clave])
        if not hhmm:
            return None
        activar(ficha, clave, True, hhmm)
        return f"Listo: a las {decir_hhmm(hhmm)}."
    if sn is None:
        return None
    activar(ficha, clave, sn)
    return "Perfecto." if sn else "Entendido, no la activo."


_NUM = {"una": 1, "uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8,
        "nueve": 9, "diez": 10, "once": 11, "doce": 12}


def leer_rango(texto: str) -> str:
    """«de 7 a 7», «de 9 de la mañana a 8 de la noche», «de 8:30 a 17:00» → '07:00-19:00'; '' si no hay."""
    import re
    t = _ll(texto)
    for w, n in _NUM.items():
        t = re.sub(rf"\b{w}\b", str(n), t)
    m = re.search(r"(?:de|desde)\s+(?:las\s+)?(\d{1,2})(?:[:.](\d{2}))?\s*(am|de la manana|pm|de la tarde)?\s*"
                  r"(?:a|hasta)\s+(?:las\s+)?(\d{1,2})(?:[:.](\d{2}))?\s*(am|de la manana|pm|de la tarde|de la noche)?", t)
    if not m:
        return ""
    h1, m1, p1, h2, m2, p2 = int(m.group(1)), int(m.group(2) or 0), m.group(3) or "", int(m.group(4)), \
        int(m.group(5) or 0), m.group(6) or ""
    if ("pm" in p1 or "tarde" in p1) and h1 < 12:
        h1 += 12
    if (("pm" in p2 or "tarde" in p2 or "noche" in p2) and h2 < 12) or (not p2 and h2 <= h1 and h2 < 12):
        h2 += 12
    if not (0 <= h1 < h2 <= 24) or m1 > 59 or m2 > 59:
        return ""
    return f"{h1:02d}:{m1:02d}-{min(h2, 23) if h2 == 24 else h2:02d}:{59 if h2 == 24 else m2:02d}"


def instrucciones_configuracion(ficha: Ficha) -> str:
    ofertas = "\n".join(f"   {i}. [{h.clave}] \"{oferta(h, ficha)}\"" for i, h in enumerate(PASO3, 1))
    from .guion import pregunta_profesion
    guion_profesion = pregunta_profesion(ficha)
    pagos = oferta(POR_CLAVE["pagos"], ficha)
    secretaria, sola, lista = g(ficha, "secretaria", "secretario"), g(ficha, "sola", "solo"), g(ficha, "lista", "listo")
    return f"""\
MODO CONFIGURACIÓN. Quien llama es TU JEFE y quiere configurarte por voz. Sigue el GUION APROBADO, en orden.
Frases cortas, rápidas (que no se aburra), una cosa a la vez, y espera su respuesta. Trátalo siempre de USTED.
No hables de minutos ni de costos.

Si dice «se equivocó», «está mal» o «volvamos»: discúlpate, repite la pregunta anterior y corrige con su nueva
respuesta (vuelve a llamar a la herramienta de esa pregunta).

1. "Hola, soy su secretaria personal. Le haré unas preguntas cortas para configurarme. Si en algún momento le
   entiendo mal, dígame «se equivocó» y volvemos a la pregunta anterior."
   "¿Cuál es su nombre y apellido?" (si da solo el nombre: "¿Y su apellido?"). Confírmalo: "Señor Juan Guevara,
   ¿es correcto su nombre?" → "Excelente."
   "{PREGUNTA_ASISTENTE}" Nada más. Llama a elegir_asistente. Masculina: "Listo. Desde la próxima llamada le
   contesta su secretario." y desde ahí habla de ti en masculino. Femenina: "Listo."
   "{asistente.pregunta_nombre(ficha)}" Llama a nombre_asistente con el nombre que diga y di la frase que te
   devuelve (en la app de su celular basta con decir «{asistente.secretaria(ficha).capitalize()}» y su orden).
2. Profesión: "{guion_profesion}" Acepta cualquiera; «profesión libre» = ninguna.
   Luego la especialidad, UNA sola pregunta y opcional (no a arquitectos ni a profesión libre): "¿Cuál es su
   especialidad?" con ejemplos de su carrera; a empresarios y comerciantes: "¿A qué se dedica su empresa?".
   SIEMPRE pregunta (no lo supongas): "¿Cómo quiere que se le denomine? Por ejemplo: doctor, ingeniero,
   licenciado, señor, o solo su nombre." Con su respuesta llama a elegir_trato (profesión, especialidad, tratamiento)
   y LEE el saludo que te devuelve: "Así voy a contestar sus llamadas: ... ¿Le parece bien?".
3. "Perfecto. Ahora le cuento lo que sé hacer." Presenta cada función, EN ESTE ORDEN, con su pregunta:
{ofertas}
   Con su respuesta llama a configurar_funcion (clave, respuesta = lo que dijo, en sus palabras) y di la frase
   corta que te devuelve. En [recados], si dice sí, pregunta: "Genial. ¿Quiere que le envíe ese tipo de avisos por
   WhatsApp ahora mismo o prefiere que se lo diga cuando la persona llame?" y llama a configurar_funcion con clave
   recados_modo. Si duda, explícale en una frase para qué sirve. Si dice "todas", actívalas todas.
4. Recordatorios: "{pagos}"
   Antes, pregunta una por una: "¿Tiene vehículo propio?", "¿Tiene hijos o personas a su cargo?", "¿Trabaja de
   forma independiente, tiene empresa o empleados?" (llama a configurar_funcion con claves vehiculo, hijos,
   independiente). Si elige AHORA, pregunta por bloques (una pregunta por bloque, solo los que le tocan) y anota
   con anotar_pago (dia, texto, mes si es anual): casa, familia, vehículo, negocio, salud, bancos. «No tengo» =
   no aplica. Con lo que elija (ahora o de a pocos) llama a configurar_funcion con clave pagos_modo. Si elige DE A
   POCOS, dile que cada mañana le preguntará 3 o 4. Luego pídele un cumpleaños o dos
   (anotar_cumpleanos). Cierra con: "Y el sueldo de su {secretaria} se lo recuerdo yo {sola}, unos días antes."
5. "{EMERGENCIAS}" "{recordatorio_agenda(ficha)}" "Antes de finalizar, ¿hay alguna instrucción, recado o
   pendiente específico que quiera dejarme anotado desde ya?" (tómala con dar_ordenes) "¿Algo más o damos por
   terminada la configuración?"
6. Llama a terminar_configuracion y LEE COMPLETO lo que te devuelve en «decir» (el control total, la
   confidencialidad y la despedida: Héctor lo exige); después llama a colgar.
Si en medio te da una orden (un recado, un pendiente), tómala con dar_ordenes y vuelve donde estabas.""" + retomar(ficha)


NOMBRES_AVANCE = {"asistente": "voz de la asistente", "nombre_asistente": "nombre de la asistente",
                  "nombre": "su nombre", "profesion": "profesión y especialidad", "tratamiento": "cómo llamarlo",
                  "pagos": "pagos del mes", "cumpleanos": "cumpleaños", "recados_modo": "cómo le avisa los recados",
                  "vehiculo": "vehículo", "hijos": "hijos", "independiente": "si es independiente"}


def retomar(ficha: Ficha) -> str:
    """Si una llamada de configuración anterior se cortó, se sigue donde quedó (Héctor 19-dic: dura más de 10 min)."""
    hecho = list(ficha.avance_config or [])
    if not hecho:
        return ""
    nombres = ", ".join(NOMBRES_AVANCE.get(k) or (oferta(POR_CLAVE[k], ficha)[:40] if k in POR_CLAVE else k)
                        for k in hecho)
    return f"""

RETOMAR: la configuración anterior se cortó a medias. YA RESPONDIÓ: {nombres} (claves: {', '.join(hecho)}).
NO repitas el saludo del paso 1 ni lo ya respondido. Empieza con: "Hola, {ficha.nombre or ''}. Seguimos con la
configuración donde nos quedamos." y continúa con la PRIMERA pregunta del guion que aún no está en esa lista."""
