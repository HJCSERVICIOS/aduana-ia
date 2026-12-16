"""Los recordatorios de pagos y fechas del guion aprobado (Héctor 16-dic 03:58).

- Unos 44 recordatorios comunes. Antes, 3 preguntas de «triaje» (¿vehículo?, ¿hijos?, ¿trabaja independiente
  o tiene empresa?) para no preguntar lo que no le toca.
- Se preguntan por BLOQUES (casa, familia, vehículo, negocio, salud y personal, bancos y documentos): una
  pregunta por bloque, no ítem por ítem.
- El cliente elige: AHORA (todos los bloques en la llamada) o DE A POCOS (un bloque cada mañana, en la agenda,
  y responde por WhatsApp).
- Cada recordatorio tiene su ritmo: cada mes (la luz, el 5), cada año (el SOAT, 15 de octubre), cada 3 meses
  (arbitrios) o cada 6 meses (mantenimiento del carro). Se recuerda UN DÍA ANTES, en la mañana.
- «No tengo», «no aplica», «ya lo pagué todo el año» → se marca «no aplica» y no se vuelve a preguntar.
"""
from __future__ import annotations

import calendar
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta

from .modelos import Ficha


def _llano(t: str) -> str:
    t = unicodedata.normalize("NFD", (t or "").lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


@dataclass(frozen=True)
class Item:
    clave: str
    nombre: str          # cómo lo dice en voz ("el internet")
    hacer: str           # cómo queda el recordatorio ("pagar el internet")
    cada: int            # meses: 1 = cada mes, 3, 6, 12 = cada año
    bloque: str
    si: str              # condición del triaje: "", "vehiculo", "hijos", "independiente", "contador"
    patron: str          # cómo reconocerlo en lo que responde


ITEMS: tuple[Item, ...] = (
    # A. Casa
    Item("internet", "el internet", "pagar el internet", 1, "casa", "", r"internet|wifi"),
    Item("telefono", "el teléfono", "pagar el teléfono", 1, "casa", "", r"telefono|celular|movil"),
    Item("luz", "la luz", "pagar la luz", 1, "casa", "", r"\bluz\b"),
    Item("agua", "el agua", "pagar el agua", 1, "casa", "", r"\bagua\b"),
    Item("gas", "el gas", "pagar el gas", 1, "casa", "", r"\bgas\b|calidda"),
    Item("cable", "el cable", "pagar el cable", 1, "casa", "", r"\bcable\b|television|directv"),
    Item("alquiler", "el alquiler", "pagar el alquiler", 1, "casa", "", r"alquiler(?! del (consultorio|local|oficina))|renta de la casa"),
    Item("mantenimiento", "el mantenimiento del edificio", "pagar el mantenimiento del edificio", 1, "casa", "",
         r"mantenimiento(?! del (carro|auto|vehiculo))"),
    Item("trabajadora", "el sueldo de la trabajadora del hogar", "pagar a la trabajadora del hogar", 1, "casa", "",
         r"trabajadora|empleada|nana"),
    Item("cochera", "la cochera", "pagar la cochera", 1, "casa", "", r"cochera|estacionamiento"),
    Item("arbitrios", "los arbitrios municipales", "pagar los arbitrios municipales", 3, "casa", "", r"arbitrio"),
    Item("predial", "el impuesto predial", "pagar el impuesto predial", 12, "casa", "", r"predial|autovaluo"),
    Item("seguro_casa", "el seguro de la casa", "pagar el seguro de la casa", 1, "casa", "", r"seguro de (la )?casa|seguro del hogar"),
    # B. Familia
    Item("colegio", "el colegio de los hijos", "pagar el colegio", 1, "familia", "hijos", r"colegio"),
    Item("universidad", "la universidad o el instituto", "pagar la universidad", 1, "familia", "hijos", r"universidad|instituto"),
    Item("pension", "la pensión de alimentos", "pasar la pensión de alimentos", 1, "familia", "", r"pension|alimentos"),
    Item("movilidad", "la movilidad escolar", "pagar la movilidad escolar", 1, "familia", "hijos", r"movilidad"),
    Item("academias", "las academias o talleres de los hijos", "pagar las academias de los hijos", 1, "familia",
         "hijos", r"academia|taller|clases de"),
    Item("matricula", "la matrícula y los útiles", "pagar la matrícula y los útiles", 12, "familia", "hijos",
         r"matricula|utiles"),
    Item("aniversario", "su aniversario de matrimonio", "su aniversario de matrimonio", 12, "familia", "",
         r"aniversario"),
    # C. Vehículo
    Item("prestamo_carro", "el préstamo del carro", "pagar el préstamo del carro", 1, "vehiculo", "vehiculo",
         r"prestamo del (carro|auto|vehiculo)|credito vehicular"),
    Item("seguro_carro", "el seguro del carro", "pagar el seguro del carro", 1, "vehiculo", "vehiculo",
         r"seguro del (carro|auto|vehiculo)|seguro vehicular|\bseguro\b"),
    Item("soat", "el SOAT", "renovar el SOAT", 12, "vehiculo", "vehiculo", r"\bsoat\b"),
    Item("revision", "la revisión técnica", "pasar la revisión técnica", 12, "vehiculo", "vehiculo", r"revision tecnica|revision"),
    Item("mant_carro", "el mantenimiento del carro", "llevar el carro a mantenimiento", 6, "vehiculo", "vehiculo",
         r"mantenimiento del (carro|auto|vehiculo)|mantenimiento|servicio del carro"),
    Item("impuesto_vehicular", "el impuesto vehicular", "pagar el impuesto vehicular", 12, "vehiculo", "vehiculo",
         r"impuesto vehicular"),
    # D. Negocio o profesión
    Item("sunat", "sus impuestos mensuales a SUNAT", "hacer la declaración mensual a SUNAT", 1, "negocio",
         "independiente", r"sunat|declaracion mensual|impuestos"),
    Item("afp", "sus aportes de AFP u ONP", "pagar sus aportes de AFP u ONP", 1, "negocio", "independiente", r"\bafp\b|\bonp\b|aporte"),
    Item("sueldos", "los sueldos de sus trabajadores", "pagar los sueldos de sus trabajadores", 1, "negocio",
         "independiente", r"sueldos|planilla"),
    Item("alquiler_local", "el alquiler del consultorio, oficina o local", "pagar el alquiler del local", 1, "negocio",
         "independiente", r"alquiler del (consultorio|local|oficina)|local|consultorio|oficina"),
    Item("vencimientos_clientes", "los vencimientos de SUNAT de sus clientes", "revisar los vencimientos de SUNAT de sus clientes",
         1, "negocio", "contador", r"vencimientos|cronograma"),
    Item("renta_anual", "la declaración anual de renta", "presentar la declaración anual de renta", 12, "negocio",
         "independiente", r"renta anual|declaracion anual"),
    Item("colegiatura", "la colegiatura de su profesión", "pagar la colegiatura", 12, "negocio", "", r"colegiatura|colegio de (abogados|medicos|ingenieros|arquitectos|contadores)|\bcmp\b|\bcal\b|\bcip\b|\bcap\b|\bccp\b"),
    # E. Salud y personal
    Item("seguro_salud", "su seguro de salud o EPS", "pagar su seguro de salud", 1, "salud", "", r"seguro de salud|\beps\b|seguro medico"),
    Item("seguro_vida", "su seguro de vida", "pagar su seguro de vida", 1, "salud", "", r"seguro de vida"),
    Item("gimnasio", "el gimnasio o el club", "pagar el gimnasio", 1, "salud", "", r"gimnasio|\bgym\b|club"),
    Item("suscripciones", "las suscripciones como Netflix", "pagar sus suscripciones", 1, "salud", "",
         r"netflix|spotify|suscripcion|streaming|disney|amazon"),
    Item("chequeo", "su chequeo médico y el dentista", "hacerse su chequeo médico", 12, "salud", "", r"chequeo|dentista"),
    Item("mascota", "las vacunas y el veterinario de su mascota", "llevar a su mascota al veterinario", 12, "salud",
         "", r"mascota|veterinari|vacuna|perro|gato"),
    # F. Bancos y documentos
    Item("tarjeta", "sus tarjetas de crédito", "pagar su tarjeta de crédito", 1, "bancos", "", r"tarjeta"),
    Item("prestamo", "su préstamo personal", "pagar su préstamo personal", 1, "bancos", "", r"prestamo(?! del (carro|auto))|credito personal"),
    Item("hipoteca", "la hipoteca", "pagar la hipoteca", 1, "bancos", "", r"hipoteca|credito hipotecario|mivivienda"),
    Item("documentos", "el vencimiento de su DNI, pasaporte o brevete", "renovar su DNI, pasaporte o brevete", 12,
         "bancos", "", r"\bdni\b|pasaporte|brevete|licencia"),
)
POR_CLAVE = {i.clave: i for i in ITEMS}

# Orden y frase de cada bloque (Héctor: «Hablemos de su casa…»)
BLOQUES: dict[str, str] = {
    "casa": "Hablemos de su casa. ¿Qué día del mes suele pagar la luz, el agua, el gas y el internet? "
            "Si también paga teléfono, cable, alquiler, mantenimiento o cochera, dígame el día.",
    "familia": "Respecto a su familia, ¿qué día paga la pensión de alimentos o el colegio de los hijos?",
    "vehiculo": "Para su vehículo, ¿qué día paga el préstamo del carro y el seguro? Y del SOAT y la revisión "
                "técnica, ¿en qué fecha vencen? (día y mes)",
    "negocio": "Para su actividad profesional, ¿qué día hace sus impuestos mensuales a SUNAT o paga los sueldos? "
               "Y la colegiatura de su profesión, ¿en qué fecha?",
    "salud": "¿Qué día paga su seguro de salud, el gimnasio o las suscripciones como Netflix?",
    "bancos": "Hoy toca revisar sus compromisos con el banco: ¿qué día paga sus tarjetas de crédito, su préstamo o "
              "la hipoteca? Y su DNI o pasaporte, ¿en qué fecha vence?",
}
ORDEN_BLOQUES = tuple(BLOQUES)

TRIAJE = (
    ("vehiculo", "Para afinar sus recordatorios, ¿tiene vehículo propio?"),
    ("hijos", "¿Tiene hijos o personas a su cargo?"),
    ("independiente", "¿Trabaja de forma independiente, tiene empresa o empleados?"),
)

MESES = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
         "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12}
_NO_APLICA = re.compile(r"\b(no tengo|no aplica|no pago|no uso|no me toca|ya lo pague|ya los pague|no hay|"
                        r"pagado todo el ano|todo el ano|ninguno|ninguna|tampoco)\b")


def aplica(i: Item, f: Ficha) -> bool:
    if i.clave in f.recordatorios_no_aplica:
        return False
    if i.si == "contador":
        from .guion import grupo
        return grupo(f) == "contabilidad"
    if i.si:
        return f.perfil.get(i.si, True) is not False
    return True


def items_del_bloque(bloque: str, f: Ficha) -> list[Item]:
    ya = {p.get("clave") for p in f.pagos_mes}
    return [i for i in ITEMS if i.bloque == bloque and aplica(i, f) and i.clave not in ya]


def bloques_que_aplican(f: Ficha) -> list[str]:
    return [b for b in ORDEN_BLOQUES if items_del_bloque(b, f)]


_FAMILIA_SIN_HIJOS = "Respecto a su familia, ¿paga alguna pensión de alimentos? ¿Y en qué fecha es su aniversario?"


def pregunta_del_bloque(bloque: str, f: Ficha | None = None) -> str:
    if bloque == "familia" and f is not None and f.perfil.get("hijos") is False:
        return _FAMILIA_SIN_HIJOS
    return BLOQUES[bloque]


def _fecha(seg: str) -> tuple[int, int] | None:
    m = re.search(r"\b(\d{1,2})\s*(?:de\s+)?(" + "|".join(MESES) + r")\b", seg)
    if m and 1 <= int(m.group(1)) <= 31:
        return int(m.group(1)), MESES[m.group(2)]
    m = re.search(r"\b(\d{1,2})\s*/\s*(\d{1,2})\b", seg)
    if m and 1 <= int(m.group(1)) <= 31 and 1 <= int(m.group(2)) <= 12:
        return int(m.group(1)), int(m.group(2))
    m = re.search(r"\b(?:el|los|dia|dias|cada)?\s*(\d{1,2})\b(?!\s*(?:de la|am|pm|:|horas|minutos|meses))", seg)
    if m and 1 <= int(m.group(1)) <= 31:
        return int(m.group(1)), 0
    return None


def leer_respuesta(texto: str, candidatos: list[Item]) -> dict[str, tuple[int, int] | str]:
    """«la luz el 5, el agua y el internet el 20, gas no tengo» → {'luz': (5, 0), 'agua': (20, 0),
    'internet': (20, 0), 'gas': 'no'}. (dia, 0) = día del mes; (dia, mes) = fecha del año; 'no' = no aplica;
    'sin_fecha' = lo nombró pero no dio fecha."""
    t = _llano(texto)
    segmentos = [s for s in re.split(r"[,;.\n]|\s+y\s+(?=(?:el|la|los|las|mi|del|de la)\s)|\bpero\b", t) if s.strip()]
    salida: dict[str, tuple[int, int] | str] = {}
    sin_fecha: list[str] = []
    for seg in segmentos:
        nombrados = [i.clave for i in candidatos if re.search(i.patron, seg) and i.clave not in salida]
        # "seguro" suelto solo cuenta para el seguro del carro si no nombró otro seguro
        if "seguro_carro" in nombrados and any(x in nombrados for x in ("seguro_salud", "seguro_vida", "seguro_casa")):
            nombrados.remove("seguro_carro")
        if "mant_carro" in nombrados and "mantenimiento" in nombrados:
            nombrados.remove("mant_carro" if not re.search(r"carro|auto|vehiculo", seg) else "mantenimiento")
        if _NO_APLICA.search(seg):
            for c in nombrados or sin_fecha:
                salida[c] = "no"
            sin_fecha = [] if not nombrados else sin_fecha
            continue
        fecha = _fecha(seg)
        if fecha:
            for c in sin_fecha + nombrados:
                salida[c] = fecha
            sin_fecha = []
        else:
            sin_fecha += nombrados
    for c in sin_fecha:
        salida.setdefault(c, "sin_fecha")
    return salida


def anotar(f: Ficha, respuestas: dict[str, tuple[int, int] | str]) -> list[str]:
    """Guarda lo que respondió. Devuelve las frases de confirmación ('la luz, el 5 de cada mes')."""
    hecho = []
    for clave, r in respuestas.items():
        i = POR_CLAVE[clave]
        if r == "no":
            if clave not in f.recordatorios_no_aplica:
                f.recordatorios_no_aplica.append(clave)
            hecho.append(f"{i.nombre}: no aplica")
            continue
        if r == "sin_fecha":
            if clave not in f.pagos_sin_fecha:
                f.pagos_sin_fecha.append(clave)
            hecho.append(f"{i.nombre}: me falta la fecha")
            continue
        dia, mes = r
        if i.cada != 1 and not mes:
            if clave not in f.pagos_sin_fecha:
                f.pagos_sin_fecha.append(clave)
            hecho.append(f"{i.nombre}: me falta el mes")
            continue
        entrada = {"clave": clave, "dia": dia, "texto": i.hacer, "cada": i.cada}
        if i.cada != 1:
            entrada["mes"] = mes
        f.pagos_mes = [p for p in f.pagos_mes if p.get("clave") != clave] + [entrada]
        if clave in f.pagos_sin_fecha:
            f.pagos_sin_fecha.remove(clave)
        f.habilidades["pagos"] = True
        hecho.append(f"{i.nombre}, el {dia}" + (f" de {_MES_NOMBRE[mes]}" if i.cada != 1 else " de cada mes"))
    return hecho


_MES_NOMBRE = {v: k for k, v in MESES.items() if k != "setiembre"}


def toca(p: dict, d: date) -> bool:
    """¿Este recordatorio cae el día d? Un 31 vale como último día en meses más cortos."""
    dia = int(p.get("dia", 0) or 0)
    if min(dia, calendar.monthrange(d.year, d.month)[1]) != d.day:
        return False
    cada = int(p.get("cada", 1) or 1)
    if cada == 1:
        return True
    mes = int(p.get("mes", 0) or 0)
    return bool(mes) and (d.month - mes) % cada == 0


def lineas_de_hoy(pagos: list[dict], hoy: date) -> list[str]:
    """Se recuerda UN DÍA ANTES (Héctor 22:52); "solo" = el día exacto que él pidió («recuérdame el 11»)."""
    manana = hoy + timedelta(days=1)
    salida = []
    for p in pagos:
        if p.get("solo"):
            if toca(p, hoy):
                salida.append(f"💳 Hoy toca {p['texto']}.")
        elif toca(p, manana):
            cuando = f"Mañana {manana.day}" if int(p.get("cada", 1) or 1) == 1 else \
                f"Mañana {manana.day} de {_MES_NOMBRE[manana.month]}"
            salida.append(f"💳 {cuando} toca {p['texto']}.")
    return salida


def pregunta_de_hoy(f: Ficha, hoy: date) -> str:
    """Modo «de a pocos»: un bloque cada mañana, hasta completar la lista. Guarda cuál se preguntó."""
    if f.modo_recordatorios != "pocos" or not f.activa("pagos"):
        return ""
    pendientes = [b for b in f.bloques_pendientes if items_del_bloque(b, f)]
    f.bloques_pendientes = pendientes
    if not pendientes:
        return ""
    bloque = pendientes[0]
    f.bloque_preguntado = {"bloque": bloque, "dia": hoy.isoformat()}
    return f"📋 Para completar sus recordatorios: {pregunta_del_bloque(bloque, f)} Respóndame por aquí."


def responder_bloque(f: Ficha, texto: str) -> str | None:
    """La respuesta por WhatsApp a la pregunta de la mañana. None = no era eso."""
    b = (f.bloque_preguntado or {}).get("bloque")
    if not b:
        return None
    candidatos = items_del_bloque(b, f)
    r = leer_respuesta(texto, candidatos)
    if not r and not _NO_APLICA.search(_llano(texto)):
        return None
    if not r:     # «no tengo nada de eso»
        for i in candidatos:
            if i.clave not in f.recordatorios_no_aplica:
                f.recordatorios_no_aplica.append(i.clave)
        hecho = ["nada de eso le aplica"]
    else:
        hecho = anotar(f, r)
    f.bloque_preguntado = {}
    if b in f.bloques_pendientes:
        f.bloques_pendientes.remove(b)
    sigue = " Mañana seguimos con otros." if [x for x in f.bloques_pendientes if items_del_bloque(x, f)] else \
        " Con eso completamos su lista."
    return "📝 Anotado: " + "; ".join(hecho) + "." + sigue


def falta_fecha(f: Ficha) -> str:
    """Lo que dijo que paga pero sin fecha: se le vuelve a pedir en la mañana."""
    if not f.pagos_sin_fecha:
        return ""
    cosas = ", ".join(POR_CLAVE[k].nombre if k in POR_CLAVE else k for k in f.pagos_sin_fecha)
    return f"❓ Me falta la fecha de: {cosas}. Dígamela cuando la tenga; por ejemplo: «la luz el 5»."


def completar_fecha(f: Ficha, texto: str) -> str | None:
    pend = [POR_CLAVE[k] for k in f.pagos_sin_fecha if k in POR_CLAVE]
    if not pend:
        return None
    r = {k: v for k, v in leer_respuesta(texto, pend).items() if v != "sin_fecha"}
    if not r and len(pend) == 1:
        fecha = _fecha(_llano(texto))
        if fecha:
            r = {pend[0].clave: fecha}
    if not r:
        return None
    return "📝 Anotado: " + "; ".join(anotar(f, r)) + "."
