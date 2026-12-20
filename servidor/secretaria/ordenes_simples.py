"""Órdenes del jefe entendidas SIN IA (gratis y al instante). Si la frase no calza, se usa Gemini.

Sirve para lo que más se dice:
  "si me llama Carmen Suárez dile que la sentencia sale el jueves; yo la llamo el viernes a las 10"
  "recuérdame llamar a Pedro Ruiz mañana a las 3 pm"
  "tengo que ir a la clínica San Pablo el lunes a las 8"
  "pase directo a mi esposa Luisa Pérez 987654321"   /   "quita el pase directo de Luisa Pérez"
  "hoy no atiendo, estoy en Chiclayo hasta las 6 pm"  (aviso para todos, con hora de fin)
  "dile a la señora María que recoja sus pruebas y que me llame mañana a las 3"  (recado + se la paso)
  "me va a llamar mi hermana Pepita García"  (cuando llame, se la paso)
  "María del Carmen tiene cita médica el jueves a las 10"  (compromiso en su agenda)
En el simulador reemplaza a Gemini; en la VPS ahorra llamadas a Gemini en las órdenes de siempre.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, timedelta

from .ordenes import Orden

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "setiembre", "octubre",
         "noviembre", "diciembre"]
DIAS = {"lunes": 0, "martes": 1, "miercoles": 2, "jueves": 3, "viernes": 4, "sabado": 5, "domingo": 6}


def _llano(t: str) -> str:
    t = unicodedata.normalize("NFKD", t or "")
    return "".join(c for c in t if not unicodedata.combining(c)).lower()


_HORA = re.compile(r"\ba\s+la(?:s)?\s+(\d{1,2})(?::|\.|\s+y\s+)?(\d{2}|media|cuarto)?\s*(am|a\.?\s?m\.?|pm|p\.?\s?m\.?|de la manana|de la tarde|de la noche)?",
                   re.IGNORECASE)


_NUMEROS = {"una": 1, "uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8,
            "nueve": 9, "diez": 10, "once": 11, "doce": 12}


def _hora(t: str) -> str:
    # «a la una de la tarde», «a las doce del día» → con cifras
    t = re.sub(r"(?i)\b(a\s+las?)\s+(" + "|".join(_NUMEROS) + r")\b", lambda m: f"{m.group(1)} {_NUMEROS[m.group(2).lower()]}",
               _llano(t))
    t = re.sub(r"\bdel dia\b", "", t)
    m = _HORA.search(t)
    if not m:
        return ""
    h = int(m.group(1))
    mm = {"media": 30, "cuarto": 15}.get(m.group(2) or "", None)
    mm = mm if mm is not None else int(m.group(2) or 0)
    suf = (m.group(3) or "").replace(".", "").replace(" ", "")
    if suf in ("pm", "delatarde", "delanoche") and h < 12:
        h += 12
    elif not suf and 1 <= h <= 7:   # "a las 3" sin am/pm: de tarde (horario de oficina)
        h += 12
    if h > 23 or mm > 59:
        return ""
    return f"{h:02d}:{mm:02d}"


def _fecha(t: str, hoy: date) -> str:
    s = _llano(t)
    if "pasado manana" in s:
        return (hoy + timedelta(days=2)).isoformat()
    if re.search(r"\bmanana\b(?! de la)", s) and not re.search(r"de la manana", s.split("manana")[0] + "manana"):
        return (hoy + timedelta(days=1)).isoformat()
    for nombre, n in DIAS.items():
        if re.search(rf"\b{nombre}\b", s):
            dias = (n - hoy.weekday()) % 7 or 7
            return (hoy + timedelta(days=dias)).isoformat()
    if re.search(r"\bhoy\b", s):
        return hoy.isoformat()
    # «el 2 de enero», «para el 28 de diciembre», «el 5/1» (si ya pasó este año, es del siguiente)
    m = re.search(r"\b(\d{1,2})\s+de\s+(" + "|".join(MESES) + r")\b", s) or re.search(r"\b(\d{1,2})/(\d{1,2})\b", s)
    if m:
        mes = MESES.index(m.group(2)) + 1 if m.group(2) in MESES else int(m.group(2))
        try:
            d = date(hoy.year, mes, int(m.group(1)))
            return (d if d >= hoy else date(hoy.year + 1, mes, int(m.group(1)))).isoformat()
        except ValueError:
            return ""
    return ""


def _nombre(texto: str) -> str:
    """Toma las palabras con mayúscula del inicio: 'Carmen Suárez dile...' → 'Carmen Suárez'."""
    palabras = re.findall(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]+", texto)
    salida = []
    for p in palabras:
        if p[0].isupper() or (salida and p.lower() in ("de", "del", "la")):
            salida.append(p)
        elif salida:
            break
    while salida and salida[-1].lower() in ("de", "del", "la"):
        salida.pop()
    return " ".join(salida)


def _sin_tiempo(t: str) -> str:
    t = re.sub(r"(?i)\ba\s+la(s)?\s+\d{1,2}([:.]\d{2}| y media| y cuarto)?\s*(am|pm|a\.\s?m\.|p\.\s?m\.|de la (mañana|tarde|noche))?", "", t)
    t = re.sub(r"(?i)\b(hoy|pasado mañana|mañana|el (lunes|martes|miércoles|miercoles|jueves|viernes|sábado|sabado|domingo))\b", "", t)
    return " ".join(t.split()).strip(" ,.;")


def interpretar(texto: str, ahora: datetime) -> list[Orden]:
    hoy = ahora.date()
    ordenes: list[Orden] = []
    for frase in re.split(r"[;\n]|(?<=\.)\s+(?=[A-ZÁÉÍÓÚ])", texto or ""):
        f = frase.strip()
        if not f:
            continue
        b = _llano(f)
        m = re.search(r"si\s+(?:me\s+)?llama(?:\s+(?:el|la|el senor|la senora|la senorita|el doctor|la doctora))?\s+(.+?)[, ]+\s*(?:dile|digale|dele|avisale|avisele|comunicale)\s+que\s+(.+)", f, re.I) \
            or re.search(r"si\s+(?:me\s+)?llama(?:\s+(?:el|la))?\s+(.+?)[, ]+\s*(?:dile|dígale|dele|avísale|avísele|comunícale)\s+que\s+(.+)", f, re.I)
        if m:
            texto = m.group(2).strip(" .")
            # «…dile que me espere, que yo lo llamo el lunes a las 10» → recado + llamar
            ml = re.search(r"[,;]?\s*(?:y\s+)?(?:que\s+)?yo\s+(?:la|lo|le)\s+(?:llamo|llamar[eé])\b(.*)$", texto, re.I)
            quien = _nombre(m.group(1))
            ordenes.append(Orden("recado", nombre=quien, texto=texto))
            if ml:
                ordenes.append(Orden("llamar", nombre=quien, texto=f"llamar a {quien}", fecha=_fecha(ml.group(1), hoy),
                                     hora=_hora(ml.group(1))))
            continue
        # "dile a la señora María que recoja sus pruebas el jueves y que me llame mañana a las 3 de la tarde"
        m = re.search(r"\b(?:dile|d[ií]gale|av[ií]sale|av[ií]sele|com[uú]nicale|com[uú]n[ií]quele)\s+(?:a\s+)?"
                      r"(?:(?:la|el)\s+)?(?:(?:se[nñ]ora|se[nñ]or|se[nñ]orita|doctora?|ingenier[oa]|mi\s+\w+)\s+)?"
                      r"(.+?)\s+que\s+(.+)", f, re.I)
        if m and _nombre(m.group(1)):
            quien = _nombre(m.group(1))
            texto = m.group(2).strip(" .")
            ordenes.append(Orden("recado", nombre=quien, texto=texto))
            ml = re.search(r"\bque\s+me\s+(?:llame|devuelva la llamada|timbre)\b(.*)", "que " + texto, re.I)
            if ml:
                ordenes.append(Orden("esperar", nombre=quien, fecha=_fecha(ml.group(1), hoy), hora=_hora(ml.group(1))))
            continue
        # "me va a llamar mi hermana Pepita García (mañana)" → cuando llame, se la paso
        m = re.search(r"\bme\s+va\s+a\s+llamar\s+(?:(?:mi|el|la)\s+(?:\w+\s+)?)?(.+)", f, re.I)
        if m and _nombre(m.group(1)):
            ordenes.append(Orden("esperar", nombre=_nombre(m.group(1)), fecha=_fecha(f, hoy), hora=_hora(f)))
            continue
        # "María del Carmen tiene cita médica el jueves a las 10" → compromiso en su agenda
        m = re.search(r"^(.+?)\s+tiene\s+(?:una\s+)?(cita|reuni[oó]n|consulta|audiencia|control|examen|operaci[oó]n)\b(.*)", f, re.I)
        if m and _nombre(m.group(1)):
            ordenes.append(Orden("hacer", texto=f"{_nombre(m.group(1))} tiene {m.group(2).lower()} {_sin_tiempo(m.group(3))}".strip(),
                                 fecha=_fecha(f, hoy), hora=_hora(f)))
            continue
        m = re.search(r"(?:yo\s+)?(?:la|lo)\s+llamo\s+(.+)", f, re.I)
        if m and ordenes and ordenes[-1].tipo == "recado":
            quien = ordenes[-1].nombre
            ordenes.append(Orden("llamar", nombre=quien, texto=f"llamar a {quien}", fecha=_fecha(m.group(1), hoy),
                                 hora=_hora(m.group(1))))
            continue
        m = re.search(r"(?:recu[eé]rdame|recordarme|tengo que|debo)\s+llamar\s+a\s+(.+)", f, re.I)
        if m:
            quien = _nombre(m.group(1))
            ordenes.append(Orden("llamar", nombre=quien, texto=f"llamar a {_sin_tiempo(m.group(1)).strip(' .')}",
                                 fecha=_fecha(f, hoy), hora=_hora(f)))
            continue
        m = re.search(r"(?:recu[eé]rdame|tengo que|debo)\s+ir\s+(?:a|al)\s+(.+)", f, re.I)
        if m:
            lugar = _sin_tiempo(m.group(1))
            ordenes.append(Orden("ir", texto=f"ir a {lugar}", fecha=_fecha(f, hoy), hora=_hora(f)))
            continue
        m = re.search(r"quita(?:r)?\s+(?:el\s+)?pase\s+directo\s+(?:a|de)?\s*(.+)", f, re.I)
        if m:
            ordenes.append(Orden("quitar_pase_directo", nombre=_nombre(m.group(1))))
            continue
        m = re.search(r"pase\s+directo\s+(?:a|para)?\s*(?:mi\s+\w+\s+)?(.+)", f, re.I)
        if m:
            num = "".join(re.findall(r"\d", m.group(1)))
            ordenes.append(Orden("pase_directo", nombre=_nombre(m.group(1)), numero=num[-9:] if len(num) >= 9 else ""))
            continue
        if re.search(r"^(?:por favor\s+)?(?:borra|quita|elimina|cancela|saca)(?:r|me)?\s+(?:el\s+)?aviso\b", b):
            ordenes.append(Orden("aviso", texto=""))
            continue
        if re.search(r"\b(hoy no atiendo|estoy (?:de viaje|en|viajando)|no estoy disponible|avisa(?:le)? a todos)\b", b):
            hora = ""
            mh = re.search(r"hasta\s+(?:las?\s+)?(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)", b)
            if mh:
                hora = _hora("a las " + mh.group(1))
            ordenes.append(Orden("aviso", texto=f.strip(" ."), hora=hora, fecha=hoy.isoformat() if hora else ""))
            continue
    return [o for o in ordenes if o.tipo != "recado" or (o.nombre and o.texto)]
