"""Pago por Yape conciliado SOLO, sin códigos (Héctor 15-dic, 8:36).

Igual que en las Dark Kitchen (el pollo):
  1. Antes de vencer, al doctor le llega la imagen del Yape de la empresa con su monto (cobro.py).
  2. El doctor yapea y manda la CAPTURA del Yapeo por WhatsApp, desde su mismo celular, a nuestro número.
  3. A la empresa le llega el aviso de Yape "te yapearon S/ 75.90 ... Juan Guevara".
  4. El bot cruza: el celular que mandó la captura = el del doctor; el monto y el nombre de la captura =
     los del aviso de Yape. Si todo calza, activa su mes (o su recarga) solo y avisa al doctor y a su
     vendedor ("Señorita María del Pilar, su doctor Juan Guevara ha cancelado S/75,90...").
  5. Si algo no calza (paga otra persona, monto distinto, falta el aviso), queda "por revisar" para que
     una persona lo confirme. Así nadie activa un mes con una captura falsa.

Gemini Flash-Lite lee la captura (monto, nombre, número de operación). El aviso de Yape llega como texto.
SUPUESTO: el formato exacto del aviso de Yape se ajusta con uno real (leer_aviso es tolerante).
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from loguru import logger

from .modelos import PLANES, RECARGAS, Ficha

VENTANA = timedelta(hours=72)   # el aviso y la captura deben estar a menos de 3 días


@dataclass
class Yapeo:
    """Un pago visto por Yape: de la captura del doctor o del aviso que le llega a la empresa."""
    monto: float
    nombre: str = ""
    celular: str = ""        # Yape suele mostrar solo los últimos dígitos
    operacion: str = ""
    fecha: datetime | None = None
    origen: str = "aviso"    # aviso | captura
    usado: bool = False
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])


_MONTO = re.compile(r"S/\.?\s*([\d.,]+)", re.IGNORECASE)


def _numero(txt: str) -> float:
    t = txt.strip().rstrip(".")
    if "," in t and "." in t:
        t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
    else:
        t = t.replace(",", ".")
    return round(float(t), 2)


def leer_aviso(texto: str, ahora: datetime) -> Yapeo | None:
    """'Juan Guevara te envió un pago por S/ 75.90' / 'Te yapearon S/ 75.90 de Juan Guevara' → Yapeo."""
    m = _MONTO.search(texto or "")
    if not m:
        return None
    resto = (texto[:m.start()] + " " + texto[m.end():])
    resto = re.sub(r"(?i)\b(yape|te|yapearon|yape[oó]|envi[oó]|un|pago|por|de|recibiste|el|la|\d+)\b", " ", resto)
    nombre = " ".join(w for w in re.split(r"[\s:,.!¡]+", resto) if w and w[0].isalpha())
    op = re.search(r"(?i)operaci[oó]n\D*(\d{5,})", texto)
    return Yapeo(_numero(m.group(1)), nombre.strip(), "", op.group(1) if op else "", ahora, "aviso")


ESQUEMA = {"type": "OBJECT", "properties": {
    "es_yape": {"type": "BOOLEAN"}, "monto": {"type": "NUMBER"}, "nombre_destino": {"type": "STRING"},
    "nombre_origen": {"type": "STRING"}, "celular": {"type": "STRING"}, "operacion": {"type": "STRING"},
    "fecha": {"type": "STRING"}}, "required": ["es_yape"]}
INSTRUCCION = ("Es la captura de un pago por Yape (Perú). Devuelve JSON: es_yape (si es un comprobante de Yape "
               "o Plin), monto en soles, nombre_origen (quien pagó, si aparece), nombre_destino (a quién se "
               "pagó), celular (dígitos que se vean), operacion (número de operación) y fecha. No inventes nada.")


async def leer_captura(api_key: str, imagen: bytes, mime: str, modelo: str, ahora: datetime) -> Yapeo | None:
    from google import genai
    from google.genai import types

    cliente = genai.Client(api_key=api_key)
    r = await cliente.aio.models.generate_content(
        model=modelo, contents=[types.Part.from_bytes(data=imagen, mime_type=mime)],
        config=types.GenerateContentConfig(system_instruction=INSTRUCCION, response_mime_type="application/json",
                                           response_schema=ESQUEMA, temperature=0))
    try:
        d = json.loads(r.text or "{}")
    except json.JSONDecodeError:
        logger.warning(f"Secretaria: la captura no se pudo leer: {r.text[:200]!r}")
        return None
    if not d.get("es_yape") or not d.get("monto"):
        return None
    return Yapeo(round(float(d["monto"]), 2), d.get("nombre_origen", ""), d.get("celular", ""),
                 d.get("operacion", ""), ahora, "captura")


def que_pago(ficha: Ficha, monto: float) -> tuple[str, str] | None:
    """Por el monto: ('plan', 'vip_75') o ('recarga', '30'). Primero su propio plan."""
    def igual(x):
        return abs(x - monto) < 0.01
    actual = PLANES.get(ficha.plan, {})
    if not actual.get("prueba") and igual(actual.get("precio", -1)):
        return "plan", ficha.plan
    for k, p in PLANES.items():
        if not p.get("prueba") and igual(p["precio"]):
            return "plan", k
    for k, r in RECARGAS.items():
        if igual(r["precio"]):
            return "recarga", k
    return None


def calza(captura: Yapeo, aviso: Yapeo, por_monto: bool = False) -> bool:
    """Mismo monto, a menos de 3 días, y (si ambos lo tienen) misma operación o mismo nombre.

    por_monto: ya hay un cobro pendiente de ese celular por ese monto: basta monto + fecha.
    """
    from .libreta import _palabras
    if aviso.usado or abs(captura.monto - aviso.monto) >= 0.01:
        return False
    if captura.fecha and aviso.fecha and abs(captura.fecha - aviso.fecha) > VENTANA:
        return False
    if captura.operacion and aviso.operacion:
        return captura.operacion == aviso.operacion
    if captura.nombre and aviso.nombre and len(_palabras(captura.nombre) & _palabras(aviso.nombre)) >= 2:
        return True
    return por_monto


def nombre_calza(ficha: Ficha, yapeo: Yapeo) -> bool:
    """¿Pagó el mismo doctor? Su nombre y apellido en el Yape (Yape a veces abrevia: 'Juan G. Guevara')."""
    from .libreta import _palabras
    return bool(yapeo.nombre) and len(_palabras(ficha.nombre) & _palabras(yapeo.nombre)) >= 2
