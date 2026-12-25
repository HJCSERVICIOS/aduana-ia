"""Buzón fuera de horario o en vacaciones (Héctor 16-dic 04:09: «el buzón toma el recado y lo agenda igual;
emergencias: timbre + WhatsApp»; 25-dic: «debe transcribir el audio a texto para el resumen»).

En la llamada real Asterisk pone el saludo, graba hasta 2 minutos en /srv/buzon/<archivo>.wav y, al colgar,
avisa a `GET /secretaria/buzon/listo`. Aquí:
  1. Gemini escucha la grabación y devuelve lo que dijo, palabra por palabra, más nombre, celular y si pide
     cita (fecha y hora).
  2. `anotar()` hace lo mismo que el simulador: cita → se separa (o agenda) y se consulta al jefe;
     emergencia → timbre + WhatsApp al instante; lo demás → recado al resumen de la noche.
  3. Si el jefe pidió avisos al instante, le llega el texto y la grabación como nota de voz.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

from loguru import logger

from .emergencia import es_emergencia
from .libreta import LIMA
from .modelos import Ficha, LlamadaDia

CARPETA = os.getenv("SECRETARIA_BUZON_DIR", "/srv/buzon")
ARCHIVO_VALIDO = re.compile(r"^[A-Za-z0-9_-]{1,80}-\d{0,15}-\d{9,11}\.wav$")
MIN_BYTES = 16000   # ~0,5 s de audio a 8 kHz / 16 bits: menos que eso = colgó sin hablar

ESQUEMA = {
    "type": "object",
    "properties": {
        "texto": {"type": "string"},
        "nombre": {"type": "string"},
        "celular": {"type": "string"},
        "mensaje": {"type": "string"},
        "cita": {"type": "string"},
    },
    "required": ["texto", "nombre", "celular", "mensaje", "cita"],
}


def instruccion(ficha: Ficha, ahora: datetime) -> str:
    quien = ficha.profesional or ficha.nombre or "el profesional"
    return (
        f"Es un mensaje que dejaron en el buzón de voz de {quien} (Lima, Perú). Hoy es "
        f"{ahora.strftime('%A %Y-%m-%d %H:%M')}. Escucha la grabación y responde en JSON:\n"
        "- texto: lo que dijo, palabra por palabra, en español. Si no se entiende nada o solo hay silencio o "
        "ruido, texto vacío. No inventes.\n"
        "- nombre: nombre y apellido de quien habla, si lo dijo (si no, vacío).\n"
        "- celular: el número que dejó para devolverle la llamada, solo dígitos (si no, vacío).\n"
        "- mensaje: el recado en una frase corta, en tercera persona (p. ej. «que lo llame mañana por el "
        "resultado de su análisis»). Vacío si no dejó mensaje.\n"
        "- cita: si pide una cita o reunión para un día y hora concretos, AAAA-MM-DDTHH:MM (calcula la fecha "
        "desde hoy; «el lunes» = el próximo lunes). Si no pide cita o no dijo la hora, vacío."
    )


async def transcribir(api_key: str, ficha: Ficha, audio: bytes, ahora: datetime, tipo: str = "audio/wav") -> dict:
    from google import genai
    from google.genai import types
    from .voz import MODELO_TEXTO, generar
    cliente = genai.Client(api_key=api_key)
    r = await generar(cliente, model=MODELO_TEXTO, contents=[types.Part.from_bytes(data=audio, mime_type=tipo)],
                      config=types.GenerateContentConfig(system_instruction=instruccion(ficha, ahora),
                                                         response_mime_type="application/json",
                                                         response_schema=ESQUEMA, temperature=0))
    return leer(r.text)


def leer(texto: str) -> dict:
    try:
        d = json.loads(texto or "{}")
    except ValueError:
        d = {}
    d = {k: str(d.get(k) or "").strip() for k in ("texto", "nombre", "celular", "mensaje", "cita")}
    d["celular"] = re.sub(r"\D", "", d["celular"])[-9:]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", d["cita"]):
        d["cita"] = ""
    return d


async def anotar(lib, avisos, f: Ficha, numero: str, d: dict, ahora: datetime, segundos: int = 0) -> list[str]:
    """Lo que dejó en el buzón → cita, emergencia o recado. Devuelve el detalle anotado (como el simulador)."""
    nombre = d.get("nombre", "")
    dice = d.get("mensaje") or d.get("texto", "")
    detalle: list[str] = []
    if d.get("cita"):
        from . import respuestas
        inicio = datetime.fromisoformat(d["cita"]).replace(tzinfo=LIMA)
        cita, decir = await respuestas.pedir_cita(lib, avisos, f, nombre, d.get("celular") or numero, inicio,
                                                  dice, ahora)
        if cita:
            detalle.append(f"cita pedida en el buzón: {decir}")
            dice = ""   # el motivo ya va con la cita
        else:   # esa hora no está libre o fuera de su horario: no se pierde, queda como recado para devolverle
            detalle.append(f"pidió cita para el {inicio.strftime('%d/%m %H:%M')} pero esa hora no está libre")
    if dice:
        if es_emergencia(d.get("texto", "") + " " + dice, f.rubro):
            from .emergencia import alertar
            await alertar(lib, avisos, f, nombre, d.get("celular") or numero, dice, ahora)
            detalle.append(f"POSIBLE EMERGENCIA: «{dice}» (le avisé al instante)")
        else:
            detalle.append(f"dejó en el buzón: {dice}")
    if d.get("celular") and d["celular"] != re.sub(r"\D", "", numero)[-9:]:
        detalle.append(f"pide que le devuelvan la llamada al {d['celular']}")
    await lib.registrar_llamada(LlamadaDia(f.cliente_id, ahora, numero, "buzon", nombre=nombre,
                                           detalle="; ".join(detalle) or "colgó sin dejar mensaje",
                                           urgente=any(x.startswith("POSIBLE") for x in detalle)))
    return detalle


async def a_ogg(wav: str) -> str:
    """La grabación como nota de voz de WhatsApp (OGG/Opus)."""
    if not shutil.which("ffmpeg"):
        return ""
    ogg = wav[:-4] + ".ogg"
    p = await asyncio.create_subprocess_exec("ffmpeg", "-y", "-loglevel", "error", "-i", wav, "-c:a", "libopus",
                                             "-b:a", "24k", ogg)
    await asyncio.wait_for(p.wait(), timeout=60)
    return ogg if os.path.exists(ogg) else ""


async def procesar(lib, avisos, api_key: str, cliente_id: str, numero: str, archivo: str,
                   ahora: datetime | None = None, transcribir_fn=None) -> dict:
    """Todo el paso de una grabación del buzón. Nunca levanta: un fallo queda en el registro de la llamada."""
    ahora = ahora or datetime.now(LIMA)
    f = await lib.ficha(cliente_id)
    if not f:
        logger.warning(f"Buzón: cliente {cliente_id!r} no existe")
        return {"ok": False}
    ruta = os.path.join(CARPETA, archivo) if ARCHIVO_VALIDO.match(archivo or "") else ""
    if not ruta or not os.path.exists(ruta) or os.path.getsize(ruta) < MIN_BYTES:
        await anotar(lib, avisos, f, numero, {}, ahora)
        return {"ok": True, "detalle": [], "vacio": True}
    with open(ruta, "rb") as fh:
        audio = fh.read()
    try:
        d = await (transcribir_fn or transcribir)(api_key, f, audio, ahora)
    except Exception as e:
        logger.error(f"Buzón: no pude transcribir {archivo}: {e}")
        d = {"texto": "", "mensaje": "dejó un mensaje de voz que no pude transcribir; escúchelo en su WhatsApp",
             "nombre": "", "celular": "", "cita": ""}
    detalle = await anotar(lib, avisos, f, numero, d, ahora)
    if f.modo_aviso == "inmediato" and not any(x.startswith("POSIBLE") for x in detalle):
        quien = d.get("nombre") or numero or "Alguien"
        texto = f"📼 Buzón: {quien} dejó este mensaje" + (f": «{d['texto']}»" if d.get("texto") else ".")
        await avisos.enviar("secretaria_mensaje", {"cliente_id": f.cliente_id, "celular": f.movil,
                                                   "celular_de_quien_llamo": d.get("celular") or numero,
                                                   "nombre": d.get("nombre", ""), "mensaje": d.get("mensaje", ""),
                                                   "texto": texto, "audio": await a_ogg(ruta)})
    return {"ok": True, "detalle": detalle, "transcripcion": d}


# ---------------- saludo del buzón con la voz de su secretaria (25-dic) ----------------
# Antes era UN audio provisional para todos. Ahora cada cliente tiene el suyo, con su nombre
# («El doctor Pérez no está disponible…») y la misma voz Piper de su secretaria o secretario. Se genera una
# sola vez por texto (gratis, en la VPS) y Asterisk lo toca desde sounds/anuncios/buzon/.
CARPETA_SALUDOS = os.path.join(os.getenv("SECRETARIA_ANUNCIOS_DIR", "/srv/anuncios"), "buzon")
SALUDO_FIJO = "aduana/buzon-secretaria"


def _limpio(cliente_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "", cliente_id)[:40] or "cliente"


def saludos_de(cliente_id: str) -> list[Path]:
    """Los saludos de ESTE cliente (dicen su nombre): se borran con su cuenta."""
    base = Path(CARPETA_SALUDOS)
    patron = re.compile(re.escape(_limpio(cliente_id)) + r"-[0-9a-f]{10}\.wav")
    return [a for a in base.iterdir() if patron.fullmatch(a.name)] if base.is_dir() else []


def _nombre_saludo(f: Ficha, texto: str, voz: str) -> str:
    import hashlib
    return f"{_limpio(f.cliente_id)}-{hashlib.sha1((texto + voz).encode()).hexdigest()[:10]}"


async def saludo(f: Ficha, motivo: str, sintetizar_fn=None) -> str:
    """Ruta para Playback() (sin extensión). Si no se puede generar, el saludo fijo de siempre."""
    from . import asistente
    from .ruteo import mensaje_buzon
    texto = mensaje_buzon(f, motivo or "fuera_de_horario")
    voz = asistente.voz_piper(f)
    nombre = _nombre_saludo(f, texto, voz)
    wav = os.path.join(CARPETA_SALUDOS, nombre + ".wav")
    if os.path.exists(wav):
        return f"anuncios/buzon/{nombre}"
    try:
        os.makedirs(CARPETA_SALUDOS, exist_ok=True)
        hecho = await (sintetizar_fn or _piper_8k)(texto, voz, wav)
    except Exception as e:
        logger.warning(f"Buzón: no pude grabar el saludo de {f.cliente_id}: {e}")
        hecho = False
    if not hecho or not os.path.exists(wav):
        return SALUDO_FIJO
    for viejo in os.listdir(CARPETA_SALUDOS):   # el saludo anterior del mismo cliente ya no sirve
        if re.fullmatch(re.escape(nombre.rsplit("-", 1)[0]) + r"-[0-9a-f]{10}\.wav", viejo) and viejo != nombre + ".wav":
            try:
                os.remove(os.path.join(CARPETA_SALUDOS, viejo))
            except OSError:
                pass
    return f"anuncios/buzon/{nombre}"


async def _piper_8k(texto: str, voz: str, wav: str) -> bool:
    """Piper → WAV 8 kHz mono (lo que Asterisk toca sin convertir)."""
    if not (shutil.which("piper") and shutil.which("ffmpeg") and os.path.exists(voz)):
        return False
    crudo = wav[:-4] + ".crudo.wav"
    p = await asyncio.create_subprocess_exec("piper", "--model", voz, "--output_file", crudo,
                                             stdin=asyncio.subprocess.PIPE)
    await asyncio.wait_for(p.communicate(texto.encode()), timeout=30)
    q = await asyncio.create_subprocess_exec("ffmpeg", "-y", "-loglevel", "error", "-i", crudo, "-ar", "8000",
                                             "-ac", "1", "-c:a", "pcm_s16le", wav)
    await asyncio.wait_for(q.wait(), timeout=30)
    if os.path.exists(crudo):
        os.remove(crudo)
    return os.path.exists(wav)
