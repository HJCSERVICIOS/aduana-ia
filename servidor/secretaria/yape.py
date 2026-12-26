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
Cómo llega el aviso (igual que en Dark Kitchen, revisado el 15-dic): el celular de cobro de la empresa
tiene la app "Notification Forwarder", que reenvía cada notificación de Yape/Plin a /secretaria/yape/aviso
(título, texto, paquete, hora). Se descartan los avisos que no son dinero que entra (te pide, yapeaste a,
promo...). La captura sola NO prueba nada: solo activa si calza con un aviso real (monto + código de
seguridad o nombre).
"""

from __future__ import annotations

import hashlib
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
    codigo: str = ""         # código de seguridad de 3 dígitos que muestra Yape
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])


_MONTO = re.compile(r"S/\.?\s*([\d.,]+)", re.IGNORECASE)


def _numero(txt: str) -> float:
    t = txt.strip().rstrip(".")
    if "," in t and "." in t:
        t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
    else:
        t = t.replace(",", ".")
    return round(float(t), 2)


# Notificaciones que NO son plata que entra (igual que el filtro de Dark Kitchen).
_NO_ES_ABONO = re.compile(r"solicit|te pide|enviaste|yapeaste a|pagaste|promo|sorteo|recarga", re.IGNORECASE)
_DE_QUIEN = (re.compile(r"(?:^|[!¡.:]\s*)([A-ZÁÉÍÓÚÑ][\wÁÉÍÓÚÑáéíóúñ.*]*(?:\s+[\wÁÉÍÓÚÑáéíóúñ.*]+){0,5}?)\s+te\s+"
                         r"(?:envi[oó]|yape[oó]|pline[oó]|transfiri[oó])", re.IGNORECASE),
             re.compile(r"recibiste\b.*?\bde\s+([A-ZÁÉÍÓÚÑ][\wÁÉÍÓÚÑáéíóúñ.*]*(?:\s+[\wÁÉÍÓÚÑáéíóúñ.*]+){0,5})",
                        re.IGNORECASE))
_CODIGO = re.compile(r"c[oó]d(?:igo|\.)?\s*de\s+seguridad\D{0,20}(\d{3})\b", re.IGNORECASE)


def id_de_aviso(paquete: str, titulo: str, texto: str, cuando: datetime) -> str:
    """El mismo aviso reenviado dos veces da el mismo id: no se cuenta doble."""
    base = f"{paquete}|{titulo}|{texto}|{cuando.replace(microsecond=0).isoformat()}"
    return "av-" + hashlib.sha256(base.encode()).hexdigest()[:20]


def leer_aviso(texto: str, ahora: datetime, id_evento: str = "") -> Yapeo | None:
    """'Juan Guevara te envió un pago por S/ 75.90. El cód. de seguridad es: 123' → Yapeo.

    None si no hay monto o si no es dinero que entra ('te pide', 'yapeaste a', promociones...)."""
    texto = texto or ""
    m = _MONTO.search(texto)
    if not m or _NO_ES_ABONO.search(texto):
        return None
    nombre = ""
    for patron in _DE_QUIEN:
        q = patron.search(texto)
        if q:
            nombre = q.group(1)
            break
    if not nombre:   # formato desconocido: lo que quede sin monto ni palabras de Yape
        resto = (texto[:m.start()] + " " + texto[m.end():])
        resto = re.sub(r"(?i)\b(yape|plin|te|yapearon|yape[oó]|envi[oó]|un|pago|por|de|recibiste|el|la|\d+)\b",
                       " ", resto)
        nombre = " ".join(w for w in re.split(r"[\s:,.!¡]+", resto) if w and w[0].isalpha())
    nombre = re.sub(r"(?i)^(yape|plin)\W+", "", nombre.strip(" .!¡:"))
    op = re.search(r"(?i)operaci[oó]n\D*(\d{5,})", texto)
    cod = _CODIGO.search(texto)
    y = Yapeo(_numero(m.group(1)), nombre.strip(), "", op.group(1) if op else "", ahora, "aviso",
              codigo=cod.group(1) if cod else "")
    if id_evento:
        y.id = id_evento
    return y


ESQUEMA = {"type": "OBJECT", "properties": {
    "es_yape": {"type": "BOOLEAN"}, "monto": {"type": "NUMBER"}, "nombre_destino": {"type": "STRING"},
    "nombre_origen": {"type": "STRING"}, "celular": {"type": "STRING"}, "operacion": {"type": "STRING"},
    "codigo_seguridad": {"type": "STRING"}, "fecha": {"type": "STRING"}}, "required": ["es_yape"]}
INSTRUCCION = ("Es la captura de un pago por Yape (Perú). Devuelve JSON: es_yape (si es un comprobante de Yape "
               "o Plin), monto en soles, nombre_origen (quien pagó, si aparece), nombre_destino (a quién se "
               "pagó), celular (dígitos que se vean), operacion (número de operación), codigo_seguridad (los 3 dígitos del código de seguridad, si se ven) y fecha. No inventes nada.")


async def leer_captura(api_key: str, imagen: bytes, mime: str, modelo: str, ahora: datetime) -> Yapeo | None:
    from google import genai
    from google.genai import types

    cliente = genai.Client(api_key=api_key)
    from .voz import generar
    r = await generar(cliente,
        model=modelo, contents=[types.Part.from_bytes(data=imagen, mime_type=mime)],
        config=types.GenerateContentConfig(system_instruction=INSTRUCCION, response_mime_type="application/json",
                                           response_schema=ESQUEMA, temperature=0))
    try:
        d = json.loads(r.text or "{}")
    except json.JSONDecodeError:
        logger.warning(f"Secretaria: Gemini no devolvió JSON al leer una captura")   # sin el contenido
        return None
    if not d.get("es_yape") or not d.get("monto"):
        return None
    return Yapeo(round(float(d["monto"]), 2), d.get("nombre_origen", ""), d.get("celular", ""),
                 d.get("operacion", ""), ahora, "captura", codigo=str(d.get("codigo_seguridad") or "")[:3])


def que_pago(ficha: Ficha, monto: float) -> tuple[str, str] | None:
    """Por el monto: ('plan', 'vip_75') o ('recarga', '30'). Primero su propio plan.
    A quien aún debe su activación asistida solo le calza el mes con la activación asistida sumada."""
    from . import cobro

    def igual(x):
        return abs(x - monto) < 0.01
    actual = PLANES.get(ficha.plan, {})
    if not actual.get("prueba") and igual(actual.get("precio", -1)):
        return "plan", ficha.plan
    for k, p in PLANES.items():
        if not p.get("prueba") and igual(cobro.precio(ficha, k)):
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
    if captura.codigo and aviso.codigo:      # el código de seguridad de Yape manda
        return captura.codigo == aviso.codigo
    if captura.operacion and aviso.operacion:
        return captura.operacion == aviso.operacion
    if aviso.codigo:
        # El aviso trae código y la captura no lo muestra: el monto solo no prueba nada (otro cliente pudo
        # pagar lo mismo hoy y alguien mandar una captura recortada o inventada para quedarse con su pago).
        return False
    if captura.nombre and aviso.nombre and len(_palabras(captura.nombre) & _palabras(aviso.nombre)) >= 2:
        return True
    return por_monto


def nombre_calza(ficha: Ficha, yapeo: Yapeo) -> bool:
    """¿Pagó el mismo doctor? Su nombre y apellido en el Yape (Yape a veces abrevia: 'Juan G. Guevara')."""
    from .libreta import _palabras
    return bool(yapeo.nombre) and len(_palabras(ficha.nombre) & _palabras(yapeo.nombre)) >= 2
