"""Gemini convierte lo que dice el jefe (nota de voz o texto libre) en órdenes.

Una sola llamada a Gemini escucha el audio y devuelve JSON: no hace falta transcribir
aparte. Se usa un modelo barato (Flash-Lite); una nota de 30 s cuesta centavos de sol.
"""

from __future__ import annotations

import json
import os
from datetime import datetime

from loguru import logger

from .agenda import decir_hora
from .modelos import Ficha
from .ordenes import TIPOS, Orden

MODELO_TEXTO = os.getenv("SECRETARIA_MODELO_TEXTO", "gemini-3.5-flash-lite")   # 20-dic: «gemini-flash-lite-latest» ya no existe (404)

INSTRUCCION = """\
Eres la secretaria de {profesional} ({negocio}). Tu jefe te da órdenes. Conviértelas en una lista JSON.
Hoy es {hoy}. Convierte "el jueves", "mañana", "el 10" en fechas AAAA-MM-DD (siempre hoy o después).

Tipos de orden:
- recado: cuando llame <nombre>, decirle <texto>. El nombre va con apellido, tal como lo dijo
  ("Juan García"): la secretaria reconoce a quien llama por nombre y apellido. Escribe el texto como lo diría la secretaria
  ("el doctor le indica que..."). Si dice un número o una clave, ponlos.
- llamar: el JEFE tiene que llamar a alguien: nombre, texto ("llamar a Carmen Suárez por su sentencia"),
  fecha y, si la dice, hora (HH:MM, 24 h). "Yo me comunico con ella el viernes a las 3" es un 'llamar'
  además del recado. Se le recuerda 10 minutos antes.
- ir: el JEFE tiene que ir a un lugar: texto ("almuerzo con Ernesto García"), lugar ("Vivaldi de
  Miraflores"), nombre si hay alguien, fecha y hora. Se le recuerda una hora antes por el tráfico.
- hacer: cualquier otra cosa que el JEFE debe hacer un día (texto, fecha, hora si la dice).
- cita: agendar a alguien: nombre, fecha, hora (HH:MM, 24 h), texto = motivo.
- pase_directo: cuando llame <nombre>, pasarle la llamada directo. UNA orden por persona
  (ej. "mis hijos Ernesto, María y Juan" = tres órdenes; agrega el parentesco al nombre: "Ernesto (hijo)").
- quitar_pase_directo: ya no pasar directo a <nombre>.
- contacto: guardar el número de <nombre>.
- trato: cómo quiere que lo nombre la secretaria: texto = señor | señora | señorita | su título
  (doctora, ingeniero...) | nombre (la palabra «nombre» si pide que lo llamen por su nombre); nombre = su nombre
  completo si lo dice.
SIEMPRE pon la fecha en AAAA-MM-DD cuando diga un día ("mañana", "el 2 de enero"); nunca la dejes vacía si la dijo.
- aviso: algo que se dice a TODOS los que llamen (texto, en tercera persona: "el doctor está viajando a
  Chiclayo en avión; aterriza a las 9 de la noche"). Si dice hasta cuándo vale ("aterrizo a las 9"),
  pon fecha y hora de fin. Texto vacío = borrar el aviso.
Si no hay ninguna orden, devuelve [].
"""

ESQUEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "tipo": {"type": "STRING", "enum": list(TIPOS)},
            "nombre": {"type": "STRING"}, "numero": {"type": "STRING"}, "texto": {"type": "STRING"},
            "fecha": {"type": "STRING"}, "hora": {"type": "STRING"}, "clave": {"type": "STRING"},
            "lugar": {"type": "STRING"},
        },
        "required": ["tipo"],
    },
}


def instruccion(ficha: Ficha, ahora: datetime) -> str:
    return INSTRUCCION.format(profesional=ficha.profesional, negocio=ficha.negocio,
                              hoy=f"{decir_hora(ahora)} ({ahora.date().isoformat()})")


def leer_respuesta(texto: str) -> list[Orden]:
    try:
        datos = json.loads(texto or "[]")
    except json.JSONDecodeError:
        logger.warning(f"Secretaria: Gemini no devolvió JSON al leer una orden")   # sin el contenido (privacidad)
        return []
    return [Orden.de_dict(d) for d in datos if isinstance(d, dict) and d.get("tipo") in TIPOS]


async def interpretar(api_key: str, ficha: Ficha, ahora: datetime, *, texto: str = "",
                      audio: bytes = b"", tipo_audio: str = "audio/ogg") -> list[Orden]:
    """Texto libre o nota de voz (WhatsApp manda audio/ogg) → órdenes."""
    from google import genai
    from google.genai import types

    partes: list = []
    if audio:
        partes.append(types.Part.from_bytes(data=audio, mime_type=tipo_audio))
    if texto:
        partes.append(texto)
    if not partes:
        return []
    cliente = genai.Client(api_key=api_key)
    r = await generar(cliente,
        model=MODELO_TEXTO, contents=partes,
        config=types.GenerateContentConfig(system_instruction=instruccion(ficha, ahora),
                                           response_mime_type="application/json", response_schema=ESQUEMA,
                                           temperature=0),
    )
    ordenes = leer_respuesta(r.text)
    if texto:
        from .ordenes_simples import _hora as hora_dicha
        con_hora = [o for o in ordenes if o.tipo in ("llamar", "ir", "hacer", "cita") and not o.hora]
        if len(con_hora) == 1 and hora_dicha(texto):
            con_hora[0].hora = hora_dicha(texto)
        from .ordenes_simples import _fecha, _hora
        sin_fecha = [o for o in ordenes if o.tipo in ("llamar", "ir", "hacer", "cita") and not _es_fecha(o.fecha)]
        if len(sin_fecha) == 1:
            sin_fecha[0].fecha = _fecha(texto, ahora.date()) or sin_fecha[0].fecha
            sin_fecha[0].hora = sin_fecha[0].hora or _hora(texto)
    return ordenes


def _es_fecha(t: str) -> bool:
    try:
        datetime.strptime(t or "", "%Y-%m-%d")
        return True
    except ValueError:
        return False


async def generar(cliente, intentos: int = 3, **kw):
    """generate_content con reintentos: Gemini a veces responde 503 (mucha demanda) o 429 (cuota por minuto).
    En las pruebas del 20-dic eso hizo fallar 8 de 170 sin reintento."""
    import asyncio
    for i in range(intentos):
        try:
            return await cliente.aio.models.generate_content(**kw)
        except Exception as e:  # noqa: BLE001
            codigo = getattr(e, "code", None) or getattr(e, "status_code", None)
            if codigo not in (429, 500, 503) or i == intentos - 1:
                raise
            logger.warning(f"Secretaria: Gemini {codigo}, reintento {i + 1}")
            await asyncio.sleep(2 * 3 ** i)    # 2 s, 6 s
