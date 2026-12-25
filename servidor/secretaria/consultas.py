"""Preguntas del jefe sobre sus llamadas, sin IA (Héctor 16-dic 04:36):
«dame un resumen de las llamadas de la mañana y si tengo alguna llamada del señor Ernesto García».
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, timedelta

from .modelos import Ficha

_PIDE = re.compile(r"^(?:y |ya |oye |dime |)(?:llamo|ha llamado|volvio a llamar) (?!a |al |para |en |por |de |esta |este |alguien)\w+|cuantas llamadas|llamo alguien|resumen|quien(es)? (me )?(ha |han )?llam|(tengo|hay) (alguna |algun |algunas |algunos )?"
                   r"(llamada|mensaje|recado)|me (ha |han )?llamad|alguien (me )?(ha )?llam|"
                   r"(las )?llamadas (de|del) (la manana|la tarde|la noche|hoy|ayer|dia)|(ha|han) llamado|"
                   r"(me )?llamo (el|la) (senor|senora|senorita|doctor|doctora|ingeniero|ingeniera)\b")
_TITULOS = r"senor|senora|senorita|doctor|doctora|ingeniero|ingeniera|licenciado|licenciada|abogado|abogada|don|dona"
_NO_NOMBRE = {"en", "por", "de", "a", "al", "esta", "este", "la", "el", "hoy", "ayer", "manana", "tarde", "noche", "dia", "nadie", "alguien", "mi", "su", "las",
              "los", "y", "si", "que", "una", "un", "alguna", "algun"}


def _llano(t: str) -> str:
    t = unicodedata.normalize("NFD", (t or "").lower())
    return " ".join("".join(c for c in t if unicodedata.category(c) != "Mn").replace(",", " ").replace("?", " ")
                    .replace("¿", " ").replace(".", " ").split())


def es_consulta(texto: str) -> bool:
    t = _llano(texto)
    if t in ("resumen", "agenda", "mi resumen", "mi agenda") or re.match(r"^(recado|aviso|si me llama|dile)\b", t):
        return False    # «resumen» solo ya tiene su comando (con lo de mañana y los recados)
    return bool(_PIDE.search(t))


def _nombre_buscado(t: str) -> str:
    m = re.search(rf"\b(?:{_TITULOS})\s+(\w+(?:\s+\w+)?)", t)
    if not m:
        m = re.search(r"(?:llamada|llamadas|llamado|mensaje|recado)s?\s+(?:de|del|de la)\s+(\w+(?:\s+\w+)?)", t)
    if not m:
        m = re.search(r"\b(?:llamo|ha llamado)\s+(\w+(?:\s+\w+)?)", t)
    if not m:
        return ""
    palabras = [w for w in m.group(1).split() if w not in _NO_NOMBRE]
    # «Ernesto García y …» → corta en la primera palabra que no es nombre
    nombre = []
    for w in m.group(1).split():
        if w in _NO_NOMBRE:
            break
        nombre.append(w)
    return " ".join(nombre or palabras[:0])


def _periodo(t: str) -> tuple[str, int, int]:
    if "manana" in t and "pasado manana" not in t and not re.search(r"\bpara manana\b", t):
        return "de la mañana", 0, 12
    if "tarde" in t:
        return "de la tarde", 12, 19
    if "noche" in t:
        return "de la noche", 19, 24
    return "de hoy", 0, 24


async def responder(libreta, ficha: Ficha, texto: str, ahora: datetime) -> str | None:
    t = _llano(texto)
    if not es_consulta(texto):
        return None
    dia: date = ahora.date() - timedelta(days=1) if re.search(r"\bayer\b", t) else ahora.date()
    cuando, desde, hasta = _periodo(t)
    if dia != ahora.date():
        cuando = cuando.replace("de hoy", "de ayer") if cuando == "de hoy" else cuando + " de ayer"
    todas = [x for x in await libreta.llamadas_del_dia(ficha.cliente_id, dia)
             if x.accion not in ("spam", "recordatorio", "jefe")]
    en_rango = [x for x in todas if desde <= x.hora.hour < hasta]
    if re.search(r"\burgente", t):   # «¿llamó alguien urgente?»
        en_rango = [x for x in en_rango if x.urgente]
        cuando = "urgentes " + cuando
    lineas = []
    quiere_resumen = bool(re.search(r"resumen|quien(es)?|llamadas (de|del)|tengo (alguna |algunas )?llamadas|cuantas|"
                                    r"alguien", t))
    buscado = _nombre_buscado(t)
    if quiere_resumen or not buscado:
        if en_rango:
            lineas.append(f"📋 Llamadas {cuando}: {len(en_rango)}.")
            for x in en_rango:
                quien = x.nombre or (f"{x.numero} (no dijo su nombre)" if x.numero else "número oculto")
                lineas.append(f"• {x.hora:%H:%M} {quien}" + (" ❗URGENTE" if x.urgente else "")
                              + (f" — {x.detalle}" if x.detalle else ""))
        else:
            lineas.append(f"📋 No hubo llamadas {cuando}.")
    if buscado:
        claves = buscado.split()
        suyas = [x for x in todas if x.nombre and all(c in _llano(x.nombre).split() for c in claves)]
        originales = {_llano(w): w.strip("¿?.,!") for w in texto.split()}   # con sus tildes: García, no Garcia
        bonito = " ".join(originales.get(w, w).capitalize() for w in buscado.split())
        if suyas:
            for x in suyas:
                lineas.append(f"✅ Sí, {x.nombre} llamó a las {x.hora:%H:%M}"
                              + (f": {x.detalle}." if x.detalle else "."))
        else:
            lineas.append(f"❌ {bonito} no ha llamado {'hoy' if dia == ahora.date() else 'ayer'}.")
        pend = [r for r in await libreta.recados(ficha.cliente_id)
                if all(c in _llano(r.para_nombre).split() for c in claves)]
        for r in pend:
            lineas.append(f"📝 Tiene un recado pendiente para {r.para_nombre}: «{r.texto}».")
    return "\n".join(lineas)
