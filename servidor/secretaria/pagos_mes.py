"""Pagos de cada mes y llamadas de empresas (Héctor 15-dic 22:49).

- Bancos, seguros y empresas NO se cortan (los robots y marcadores sí: eso lo hace el portero de Aduana).
  La secretaria pregunta para qué llaman y lo pone en el resumen ("llamaron del BBVA para ofrecerle una
  tarjeta"). Si la misma empresa llama 3 veces en 30 días, le pregunta al jefe qué responderles:
  «córtales» = se les despide sin tomar mensaje; otra cosa = eso se les dice cuando llamen.
- Si en la respuesta (o en el mensaje de quien llamó) aparece un pago con día ("pago el 14", "los 12 la
  pensión de los chicos"), le ofrece recordárselo cada mes el día anterior en la mañana.
- También por orden directa: «recuérdame el 11 de cada mes pagar la pensión de mis hijos».
Funciones que se activan en la configuración: "empresas" y "pagos".
"""
from __future__ import annotations

import re
import unicodedata

EMPRESAS = ("BBVA", "BCP", "Interbank", "Scotiabank", "BanBif", "Banco Pichincha", "Banco de la Nación", "Mibanco",
            "Falabella", "Ripley", "Oechsle", "Caja Arequipa", "Caja Huancayo", "Caja Piura", "Caja Trujillo",
            "Caja Cusco", "Caja Sullana", "Compartamos", "Rímac", "Pacífico", "Mapfre", "La Positiva", "Interseguro",
            "Sanitas", "Claro", "Movistar", "Entel", "Bitel", "Win", "DirecTV", "Luz del Sur", "Enel", "Sedapal",
            "Cálidda", "Sunat", "Efectiva", "Crediscotia", "Financiera Oh", "Diners", "American Express")
VECES_PARA_PREGUNTAR = 3
SEGUROS = {"Rímac", "Pacífico", "Mapfre", "La Positiva", "Interseguro", "Sanitas"}
OTRAS = {"Claro", "Movistar", "Entel", "Bitel", "Win", "DirecTV", "Luz del Sur", "Enel", "Sedapal", "Cálidda", "Sunat"}


def rubro_empresa(empresa: str) -> str:
    """'bancos' | 'seguros' | 'empresas': cada uno se activa aparte en la configuración (Héctor 23:34)."""
    t = _llano(empresa)
    if empresa in SEGUROS or re.search(r"seguro|asegurador", t):
        return "seguros"
    if empresa in OTRAS:
        return "empresas"
    if empresa in EMPRESAS or re.search(r"banco|caja|financiera", t):
        return "bancos"
    return "empresas"


def _llano(t: str) -> str:
    t = unicodedata.normalize("NFD", (t or "").lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def empresa_de(texto: str) -> str:
    """'Llamo del Banco BBVA por su tarjeta' → 'BBVA'. '' si no es una empresa conocida."""
    t = " " + _llano(texto) + " "
    for e in EMPRESAS:
        if re.search(rf"[^a-z]{re.escape(_llano(e))}[^a-z]", t):
            return e
    m = re.search(r"\b(?:llamo|llamamos|le llamo|le llamamos|le habla\w*|soy \w+) (?:de|del|de la) "
                  r"((?:banco|caja|financiera|seguros?|aseguradora|empresa|compa[ñn]ia) [\w&]+(?: [\w&]+)?)", t)
    return " ".join(w.capitalize() for w in m.group(1).split()) if m else ""


def dia_de_pago(texto: str) -> int | None:
    """'pago el 14' / 'los días 12' / 'el 5 de cada mes' → 14 / 12 / 5, solo si habla de un pago."""
    t = _llano(texto)
    if not re.search(r"pag|pension|cuota|deuda|venc|recibo|tarjeta|abon|deposit|transfer|mensualidad|alquiler", t):
        return None
    m = re.search(r"\b(?:el|los|cada|todos los)\s+(?:dias?\s+)?(\d{1,2})\b(?!\s*(?:de la|am|pm|:|horas))", t)
    if not m:
        return None
    d = int(m.group(1))
    return d if 1 <= d <= 31 else None


def concepto(texto: str, quien: str = "") -> str:
    """Qué hay que pagar, para el recordatorio: 'su tarjeta de crédito BBVA', 'la pensión de sus hijos'."""
    t = _llano(texto)
    if "pension" in t:
        return "la pensión de sus hijos" if re.search(r"hij|chicos|nin", t) else "la pensión"
    for clave, dicho in (("tarjeta", "su tarjeta de crédito"), ("internet", "el internet"), ("luz", "la luz"),
                         ("agua", "el agua"), ("alquiler", "el alquiler"), ("cuota", "su cuota"),
                         ("prestamo", "su préstamo"), ("seguro", "su seguro")):
        if clave in t:
            return f"{dicho} {quien}".strip() if quien and clave in ("tarjeta", "cuota", "prestamo", "seguro") else dicho
    return f"su pago a {quien}" if quien else "su pago"


_ORDEN = re.compile(r"(?i)^\s*(?:recu[eé]rd[ae]me|av[ií]s[ae]me)\s+(?:el|los)\s+(?:d[ií]as?\s+)?(\d{1,2})\s+de\s+cada\s+mes"
                    r"\s+(?:que\s+(?:tengo\s+que|debo)\s+)?(.+?)[.!]*$")


def leer_orden(texto: str) -> tuple[int, str] | None:
    """«recuérdame el 11 de cada mes pagar la pensión de mis hijos» → (11, 'pagar la pensión de sus hijos')."""
    m = _ORDEN.match(texto or "")
    if not m or not 1 <= int(m.group(1)) <= 31:
        return None
    que = m.group(2).strip()
    que = re.sub(r"(?i)\bmis\b", "sus", re.sub(r"(?i)\bmi\b", "su", que))
    return int(m.group(1)), que


# Héctor 22:50: en la configuración se le pregunta uno por uno (sí/no y qué día).
COMUNES = (("telefono", "el pago de su teléfono celular", "pagar su teléfono"),
           ("internet", "el pago del internet de su casa", "pagar el internet"),
           ("luz", "el recibo de la luz", "pagar la luz"),
           ("agua", "el recibo del agua", "pagar el agua"),
           ("alquiler", "el alquiler", "pagar el alquiler"),
           ("tarjeta", "el pago de su tarjeta de crédito", "pagar su tarjeta de crédito"),
           ("pension", "la pensión de sus hijos", "pasar la pensión de sus hijos"),
           ("colegio", "la pensión del colegio", "pagar el colegio"))


def lineas_de_hoy(pagos: list[dict], hoy) -> list[str]:
    """Héctor 22:52: se recuerda UN DÍA ANTES de la fecha de pago ('💳 Mañana 12 toca pasar la pensión…').
    Un 31 vale como último día en meses más cortos. "solo": el día exacto que él pidió («recuérdame el 11»)."""
    import calendar
    from datetime import timedelta
    manana = hoy + timedelta(days=1)
    ult_hoy = calendar.monthrange(hoy.year, hoy.month)[1]
    ult_man = calendar.monthrange(manana.year, manana.month)[1]
    salida = []
    for p in pagos:
        d = int(p.get("dia", 0) or 0)
        if p.get("solo"):
            if min(d, ult_hoy) == hoy.day:
                salida.append(f"💳 Hoy toca {p['texto']}.")
        elif min(d, ult_man) == manana.day:
            salida.append(f"💳 Mañana {manana.day} toca {p['texto']}.")
    return salida


_PALABRAS = {"telefono": r"tel[eé]fono|celular|m[oó]vil|plan", "internet": r"internet|wifi", "luz": r"\bluz\b",
             "agua": r"\bagua\b", "alquiler": r"alquiler|renta", "tarjeta": r"tarjeta",
             "pension": r"pensi[oó]n de (mis|los) hij|pensi[oó]n de los chicos|alimentos", "colegio": r"colegio"}


def por_clave(clave: str) -> tuple[str, str, str]:
    return next(x for x in COMUNES if x[0] == clave)


def pedir_fechas(f) -> str:
    """Héctor 22:51: si no recordaba la fecha, al día siguiente se la vuelve a pedir."""
    if not f.pagos_sin_fecha:
        return ""
    cosas = ", ".join(por_clave(k)[1] for k in f.pagos_sin_fecha)
    return (f"❓ Me falta la fecha de pago de: {cosas}. Cuando la tenga, dígamela; por ejemplo: "
            "«el teléfono lo pago el 15».")


def completar_fecha(f, texto: str) -> str | None:
    """«el teléfono lo pago el 15» → anota el pago pendiente de fecha. Devuelve lo anotado o None."""
    if not f.pagos_sin_fecha:
        return None
    m = re.search(r"\b(?:el|los|d[ií]a)\s+(\d{1,2})\b", texto or "", re.I)
    if not m or not 1 <= int(m.group(1)) <= 31:
        return None
    for clave in list(f.pagos_sin_fecha):
        if re.search(_PALABRAS[clave], texto, re.I) or len(f.pagos_sin_fecha) == 1:
            from .configuracion import anotar_pago
            f.pagos_sin_fecha.remove(clave)
            return anotar_pago(f, int(m.group(1)), por_clave(clave)[2])
    return None
