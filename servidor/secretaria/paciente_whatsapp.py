"""El paciente (o cliente) le ESCRIBE a la secretaria y saca su cita con números (guion de Héctor, 25-dic).

    «Doctor, necesito cita para mañana»  → saluda y pregunta para qué, con opciones numeradas
    «1»                                  → ofrece una hora de la mañana y una de la tarde, las dos libres de verdad
    «10:30»                              → la separa, y le recuerda una hora antes

Todos los clientes comparten un solo número de WhatsApp, así que hace falta saber a qué doctor le escriben. Cada
cliente tiene su enlace («mi enlace de citas»), que abre el chat con su código ya puesto. Sin IA: no cuesta nada.
Si el cliente pidió que le consulten sus citas, se le dice «se la consulto», nunca «confirmada».
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta

from . import agenda
from . import llamada_simulada as ls
from .modelos import Ficha, LlamadaDia, una_cita
from .profesiones import perfil
from .tratamiento import a_quien, saludo

OCIOSA = timedelta(minutes=30)       # sin escribir en este rato: la conversación empieza de nuevo
MAX_CONVERSACIONES = 2000
MARCA = " (por WhatsApp)"            # en el motivo de la cita: a esa persona se le recuerda una hora antes
_EMOJI = ("1️⃣", "2️⃣", "3️⃣")


@dataclass
class Conversacion:
    cliente_id: str
    vista: datetime
    paso: str = "opciones"           # opciones | hora | preferencia | nombre | mas | fin
    nombre: str = ""
    para: str = ""                   # la opción elegida
    pedido: str = ""                 # lo primero que escribió («para mañana»)
    horas: list[datetime] = field(default_factory=list)
    elegida: datetime | None = None


# ---------------- el enlace de cada cliente ----------------

def codigo(f: Ficha) -> str:
    return "C" + hashlib.sha1(("citas:" + f.cliente_id).encode()).hexdigest()[:7].upper()


def leer_codigo(texto: str) -> str:
    m = re.search(r"\b(C[0-9A-F]{7})\b", (texto or "").upper())
    return m.group(1) if m else ""


def enlace(f: Ficha, whatsapp_empresa: str) -> str:
    from .referidos import _wa
    return _wa(whatsapp_empresa, f"Hola, quiero {una_cita(f)} con {f.profesional or f.nombre} ({codigo(f)})")


# ---------------- la conversación ----------------

def opciones(f: Ficha) -> list[str]:
    if f.rubro == "medico":
        return [f.especialidad.capitalize() or "Cardiología", "Medicina general", "Otra"]
    return [m[:1].upper() + m[1:] for m in perfil(f.rubro).motivos[:2]] + ["Otro motivo"]


def _numeradas(cosas: list[str]) -> str:
    return "\n".join(f"{_EMOJI[i]} {x}" for i, x in enumerate(cosas))


def dos_horas(libres: list[datetime], pedido: str, hoy: date) -> list[datetime]:
    """Una de la mañana y una de la tarde del día que pidió (o del primero con espacio)."""
    if not libres:
        return []
    t = ls._llano(pedido)
    dia = hoy + timedelta(days=1) if re.search(r"\bmanana\b", t.replace("de la manana", "")) else None
    dias = [h.date() for h in libres]
    dia = dia if dia in dias else dias[0]
    del_dia = [h for h in libres if h.date() == dia]
    am, pm = [h for h in del_dia if h.hour < 12], [h for h in del_dia if h.hour >= 12]
    mejor = lambda horas, hh: min(horas, key=lambda h: abs(h.hour + h.minute / 60 - hh))
    if am and pm:
        return [mejor(am, 10.5), mejor(pm, 16)]
    return [del_dia[0]] + [h for h in libres if h - del_dia[0] >= timedelta(hours=1)][:1]


async def _ofrecer(lib, f: Ficha, c: Conversacion, ahora: datetime) -> str:
    c.horas = dos_horas(await agenda.horarios_libres(lib, f, ahora, maximo=60), c.pedido, ahora.date())
    if not c.horas:                  # no puso su horario de citas: no se inventa ninguna hora
        c.paso = "preferencia"
        return f"¿Qué día y a qué hora le conviene? Se lo consulto {a_quien(f.profesional or f.nombre)}."
    c.paso = "hora"
    return "✅ Perfecto. Tengo disponible:\n" + _numeradas([agenda.decir_hora(h) for h in c.horas]) + "\n¿Cuál prefiere?"


async def _separar(lib, avisos, f: Ficha, c: Conversacion, celular: str, ahora: datetime) -> str:
    from .respuestas import pedir_cita
    sola = f.agendar == "sola"
    cita, decir = await pedir_cita(lib, avisos, f, c.nombre, celular, c.elegida, c.para + MARCA, ahora)
    if not cita:                     # se la ganaron mientras escribía
        return "Esa hora se acaba de ocupar. " + await _ofrecer(lib, f, c, ahora)
    c.paso = "mas"
    await lib.registrar_llamada(LlamadaDia(f.cliente_id, ahora, celular, "secretaria", nombre=c.nombre, segundos=0,
                                           detalle=f"escribió por WhatsApp: {una_cita(f)} para el "
                                                   f"{agenda.decir_hora(cita.inicio)}"))
    if not sola:
        return f"{decir}\n¿Necesita algo más?"
    donde = f"\n📍 {f.direccion}" if f.direccion else ""
    return (f"🎉 Cita confirmada para el {agenda.decir_dia(cita.inicio.date())} {agenda.a_las(cita.inicio)}.{donde}\n"
            "Le enviaré un recordatorio 1 hora antes.\n¿Necesita algo más?")


async def _elegir(lib, avisos, f, c, celular, ahora) -> str:
    if not c.nombre:
        c.paso = "nombre"
        return "¿A nombre de quién la anoto? Escríbame nombre y apellido, por favor."
    return await _separar(lib, avisos, f, c, celular, ahora)


async def _pasar_mensaje(lib, avisos, f: Ficha, c: Conversacion, texto: str, celular: str, ahora: datetime):
    quien = c.nombre or "alguien que no dio su nombre"
    await lib.registrar_llamada(LlamadaDia(f.cliente_id, ahora, celular, "secretaria", nombre=c.nombre, segundos=0,
                                           detalle=f"escribió por WhatsApp: {texto[:200]}"))
    await avisos.enviar("secretaria_mensaje", {"cliente_id": f.cliente_id, "celular": f.movil, "nombre": quien,
                                               "mensaje": texto[:300], "celular_de_quien_llamo": celular,
                                               "texto": f"📩 {quien} le escribió por WhatsApp: «{texto[:300]}»"})


async def responder(lib, avisos, f: Ficha, c: Conversacion, texto: str, celular: str, ahora: datetime,
                    empieza: bool = False) -> str:
    """Contesta lo que escribió. celular: el de quien escribe (para avisarle y recordarle)."""
    from .emergencia import alertar, es_emergencia
    c.vista = ahora
    t, jefe = ls._llano(texto), a_quien(f.profesional or f.nombre)
    if es_emergencia(texto, f.rubro):
        await alertar(lib, avisos, f, c.nombre, celular, texto, ahora)
        return (f"🚨 Ya le avisé {jefe}. Si hay una vida en riesgo, llame ahora al 106 (SAMU), al 116 (Bomberos) o al "
                "105 (Policía).")
    if empieza:
        c.pedido = texto
        momento = "Buenos días" if ahora.hour < 12 else "Buenas tardes" if ahora.hour < 19 else "Buenas noches"
        para = "¿Para qué especialidad necesita la cita?" if f.rubro == "medico" else f"¿Para qué desea {una_cita(f)}?"
        return f"📅 {saludo(f, momento)}\n\n{para}\n{_numeradas(opciones(f))}\n\n(Responda con el número)"
    if c.paso == "opciones":
        lista = opciones(f)
        m = re.match(r"\D*([1-3])\b", t)
        i = int(m.group(1)) - 1 if m else next((i for i, o in enumerate(lista) if ls._llano(o) in t), None)
        if i is None and len(t.split()) < 2:
            return f"Respóndame con el número, por favor:\n{_numeradas(lista)}"
        c.para = lista[i] if i is not None else texto[:80]
        return await _ofrecer(lib, f, c, ahora)
    if c.paso == "hora":
        c.elegida = elegir_hora(texto, c.horas)
        if c.elegida:
            return await _elegir(lib, avisos, f, c, celular, ahora)
        c.paso = "preferencia"
    if c.paso == "preferencia":
        await _pasar_mensaje(lib, avisos, f, c, f"pide {una_cita(f)} ({c.para}); prefiere: {texto}", celular, ahora)
        c.paso = "mas"
        return f"Anotado. Se lo consulto {jefe} y le escribimos por aquí. ¿Necesita algo más?"
    if c.paso == "nombre":
        c.nombre = ls.leer_nombre(texto)
        if len(c.nombre.split()) < 2:
            c.nombre = ""
            return "Escríbame nombre y apellido, por favor. Por ejemplo: Juan García."
        return await _separar(lib, avisos, f, c, celular, ahora)
    if ls.es_despedida(texto) or re.fullmatch(r"(muchas |ok |listo )?gracias.*", t):
        c.paso = "fin"
        return "¡Con gusto! Que tenga buen día."
    await _pasar_mensaje(lib, avisos, f, c, texto, celular, ahora)
    return f"Le paso su mensaje {jefe}. ¿Necesita algo más?"


_NUMEROS = {"una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8, "nueve": 9,
            "diez": 10, "once": 11, "doce": 12}


def elegir_hora(texto: str, horas: list[datetime]) -> datetime | None:
    """«1», «la primera», «10:30», «a las cuatro», «el martes», «sí» → cuál de las ofrecidas; None si pide otra."""
    t = ls._llano(re.sub(r"(\d)[:.](\d\d)", r"\1 y \2", texto or ""))
    if re.search(r"\b(ninguna|otra|otro|no puedo)\b", t):
        return None
    if re.search(r"\b(primera|primero|cualquiera|la que sea)\b", t):
        return horas[0]
    if re.search(r"\b(segunda|segundo|ultima)\b", t):
        return horas[-1]
    m = re.search(r"\b(?:a )?las? (\d{1,2}|" + "|".join(_NUMEROS) + r")\b(?: y (\d\d|media))?", t) or re.search(
        r"\b(\d{1,2})(?: y (\d\d|media)|(?= ?(?:am|pm|a m|p m|de la)\b)|$)", t)
    hora = minuto = None
    if m:
        hora = int(m.group(1)) if m.group(1).isdigit() else _NUMEROS[m.group(1)]
        minuto = {"media": 30, None: None}.get(m.group(2), int(m.group(2)) if (m.group(2) or "").isdigit() else None)
    # La hora manda; si no la dijo, el día. Tiene que quedar UNA sola.
    quedan = [h for h in horas if hora is None or (h.hour % 12 or 12) == (hora % 12 or 12)
              and (minuto is None or h.minute == minuto)]
    if not quedan and t in ("1", "2") and len(horas) >= int(t):      # el número de la lista
        return horas[int(t) - 1]
    dichos = [h for h in quedan if ls._llano(agenda.DIAS_ES[h.weekday()]) in t]
    if not dichos and any(ls._llano(d) in t for d in agenda.DIAS_ES):
        return None
    quedan = dichos or quedan
    if hora is not None or dichos:
        return quedan[0] if len(quedan) == 1 else None
    return horas[0] if ls.si_o_no(texto) else None


# ---------------- con clientes de verdad ----------------

async def entra(lib, avisos, conversaciones: dict, celular: str, texto: str, ahora: datetime,
                nombre: str = "") -> str | None:
    """Escribe alguien que no es cliente. None = no trae código ni venía conversando: no es para nosotros."""
    from .activacion import por_pagar
    cod, c = leer_codigo(texto), conversaciones.get(celular)
    if cod:
        f = next((x for x in await lib.todas_las_fichas() if codigo(x) == cod), None)
    elif c and c.paso != "fin" and ahora - c.vista < OCIOSA:
        f = await lib.ficha(c.cliente_id)
    else:
        return None
    if not f:
        return None
    if por_pagar(f) or not f.activa("citas"):
        conversaciones.pop(celular, None)
        return "Por ahora no puedo agendar por aquí. Por favor, llame directamente. Gracias."
    if cod:
        while len(conversaciones) >= MAX_CONVERSACIONES:
            conversaciones.pop(next(iter(conversaciones)))
        conversaciones[celular] = c = Conversacion(f.cliente_id, ahora)
        texto = re.sub(r"\(?\b" + cod + r"\b\)?", "", texto, flags=re.I).strip()
    return await responder(lib, avisos, f, c, texto, celular, ahora, empieza=bool(cod))


async def recordar_citas(lib, avisos, f: Ficha, ahora: datetime, enviados: set) -> None:
    """Una hora antes, a quien sacó su cita por WhatsApp. Corre cada minuto (resumen.revisar)."""
    from .minutos import cobrar_lectura
    from .resumen import SEGUNDOS_PLANTILLA_WHATSAPP
    por_confirmar = {str(p.get("cita_id")) for p in f.por_confirmar}
    for x in await lib.citas_entre(f.cliente_id, ahora, ahora + timedelta(minutes=61)):
        clave = (f.cliente_id, f"cita-{x.id}", ahora.date())
        falta = (x.inicio - ahora).total_seconds() / 60
        if not (55 < falta <= 60) or not x.telefono or not x.motivo.endswith(MARCA) or clave in enviados \
                or str(x.id) in por_confirmar:
            continue
        enviados.add(clave)
        donde = f" Dirección: {f.direccion}." if f.direccion else ""
        texto = (f"⏰ {x.nombre}, le recuerdo su cita con {f.profesional or f.nombre} "
                 f"hoy {agenda.a_las(x.inicio)}.{donde}")
        await cobrar_lectura(lib, f, texto, ahora, f"recordatorio de cita a {x.nombre}", SEGUNDOS_PLANTILLA_WHATSAPP)
        await avisos.enviar("secretaria_aviso_whatsapp", {"cliente_id": f.cliente_id, "numero": x.telefono,
                                                          "nombre": x.nombre, "texto": texto, "plantilla": True})


def demo(f: Ficha) -> Ficha:
    """En la demo la secretaria agenda sola, para que el cliente vea la cita confirmada al toque."""
    return replace(f, agendar="sola")
