"""Servicio post-llamada: transcribe, pone pito y deja el audio para revisión humana.

Flujo (todo dentro del VPS, sin gastar IA de pago):
  1. El bot termina una llamada troleada y avisa: POST /procesar {"archivo": "<id>.wav.cif"}.
  2. faster-whisper transcribe con tiempos por palabra.
  3. pitar.py decide qué tapar y FFmpeg pone el pito.
  4. Queda en revision/pendientes/<id>/ y n8n manda un WhatsApp al revisor
     con el texto tapado, un enlace firmado para escuchar y botones Publicar/Descartar.
  5. El revisor decide: POST /revision/<id> → se mueve a aprobados/ o descartados/.

Nada sale a Radio Chacota sin pasar por aprobados/. Los audios se guardan cifrados
(comun/grabaciones.py), lo descartado se borra en el acto y lo que nadie revisa, a los 30 días.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path

import httpx
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse
from loguru import logger
from pydantic import BaseModel

from comun.grabaciones import (
    EXT, TEMPORAL, abierta, abrir, borrar_viejas, cifrar_sueltas, dias, dias_evidencia, guardar,
)

from .pitar import Palabra, comando_ffmpeg, tramos_sensibles

CARPETA_GRABACIONES = Path(os.getenv("RECORDINGS_DIR", "/srv/grabaciones"))
CARPETA_REVISION = Path(os.getenv("REVISION_DIR", "/srv/revision"))
URL_PUBLICA = os.getenv("URL_PUBLICA_API", "").rstrip("/")  # p. ej. https://api.tu-dominio.pe
MODELO = os.getenv("WHISPER_MODELO", "small")
DIAS_ENLACE = 7
ID_VALIDO = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def limpiar():
    cifrar_sueltas(CARPETA_REVISION)
    for carpeta, plazo in (("pendientes", dias()), ("descartados", 1), ("aprobados", dias_evidencia())):
        borrar_viejas(CARPETA_REVISION / carpeta, plazo)


async def _limpieza_diaria():
    while True:
        try:
            await asyncio.to_thread(limpiar)
        except Exception as e:
            logger.error(f"Falló la limpieza de audios (se reintenta mañana): {e}")
        await asyncio.sleep(24 * 3600)


@asynccontextmanager
async def _vida(_app):
    tarea = asyncio.create_task(_limpieza_diaria())
    yield
    tarea.cancel()


app = FastAPI(title="Aduana IA post-llamada", lifespan=_vida, docs_url=None, redoc_url=None, openapi_url=None)
_modelo = None
_cola = asyncio.Semaphore(1)  # una transcripción a la vez: no ahogar al VPS


def _token() -> str:
    return os.getenv("API_TOKEN", "")


def _webhook() -> str:
    return os.getenv("N8N_WEBHOOK_URL", "")


def firma(llamada_id: str, vence: int) -> str:
    """Firma del enlace para escuchar el audio desde WhatsApp (no puede mandar cabeceras)."""
    return hmac.new(_token().encode(), f"audio:{llamada_id}:{vence}".encode(), hashlib.sha256).hexdigest()[:32]


def enlace(llamada_id: str) -> str:
    vence = int(time.time()) + DIAS_ENLACE * 86400
    return f"{URL_PUBLICA}/revision/{llamada_id}/audio?v={vence}&f={firma(llamada_id, vence)}"


def _autorizar(token: str | None):
    esperado = _token()
    if not esperado or not token or not hmac.compare_digest(token.encode(), esperado.encode()):
        raise HTTPException(status_code=401, detail="Token inválido")


def _solo_local(req: Request):
    if req.client is None or req.client.host not in ("127.0.0.1", "::1", "testclient"):
        raise HTTPException(status_code=403, detail="Solo desde el mismo servidor")


def _id_de_archivo(archivo: str) -> str:
    nombre = Path(archivo).name
    llamada_id = nombre.removesuffix(EXT)
    if nombre != archivo or not nombre.endswith(EXT) or not ID_VALIDO.match(llamada_id):
        raise HTTPException(status_code=400, detail="archivo inválido")
    return llamada_id


def _validar_id(llamada_id: str):
    if not ID_VALIDO.match(llamada_id):
        raise HTTPException(status_code=400, detail="id inválido")


def transcribir(ruta: Path) -> list[Palabra]:
    """faster-whisper en CPU. Se carga una sola vez (tarda unos segundos)."""
    global _modelo
    if _modelo is None:
        from faster_whisper import WhisperModel  # import tardío: las pruebas no lo necesitan
        _modelo = WhisperModel(MODELO, device="cpu", compute_type="int8")
    segmentos, _ = _modelo.transcribe(str(ruta), language="es", word_timestamps=True, vad_filter=True)
    return [Palabra(w.word.strip(), w.start, w.end) for s in segmentos for w in (s.words or [])]


def texto_tapado(palabras: list[Palabra], tramos) -> str:
    def tapada(p: Palabra) -> bool:
        return any(t.inicio <= p.inicio and p.fin <= t.fin for t in tramos)
    return " ".join("[pito]" if tapada(p) else p.texto for p in palabras)


async def _avisar(evento: dict):
    if not _webhook():
        logger.info(f"[aviso sin webhook] {evento}")
        return
    try:
        async with httpx.AsyncClient(timeout=6.0) as c:
            (await c.post(_webhook(), json=evento)).raise_for_status()
    except Exception as e:
        logger.error(f"No se pudo avisar a n8n (revision): {e}")


async def procesar(llamada_id: str, datos: dict):
    origen = CARPETA_GRABACIONES / f"{llamada_id}{EXT}"
    destino = CARPETA_REVISION / "pendientes" / llamada_id
    async with _cola:
        try:
            with abierta(origen) as audio:   # descifrado solo en memoria
                palabras = await asyncio.to_thread(transcribir, audio)
                tramos = tramos_sensibles(palabras)
                con_pito = audio.with_name("pito.wav")
                cmd = comando_ffmpeg(str(audio), str(con_pito), tramos)
                await asyncio.to_thread(subprocess.run, cmd, check=True, timeout=300)
                guardar(destino / f"audio{EXT}", con_pito.read_bytes())
            texto = texto_tapado(palabras, tramos)
            ficha = {"llamada_id": llamada_id, **datos, "texto": texto,
                     "tramos": [asdict(t) for t in tramos]}
            (destino / "ficha.json").write_text(json.dumps(ficha, ensure_ascii=False, indent=1))
        except Exception as e:
            logger.exception(f"[{llamada_id}] post-llamada falló: {e}")
            return
    escuchar = enlace(llamada_id) if URL_PUBLICA else ""
    await _avisar({"evento": "revision", "llamada_id": llamada_id, "texto": texto[:700],
                   "pitos": len(tramos), "escuchar": escuchar, **datos})
    logger.info(f"[{llamada_id}] listo para revisión ({len(tramos)} pitos)")


class Pedido(BaseModel):
    archivo: str
    categoria: str = ""
    duracion_s: float = 0


class Veredicto(BaseModel):
    decision: str  # "aprobar" | "descartar"


@app.get("/salud")
async def salud():
    return {"ok": True}


@app.post("/procesar")
async def pedir(cuerpo: Pedido, req: Request, tareas: BackgroundTasks):
    _solo_local(req)
    llamada_id = _id_de_archivo(cuerpo.archivo)
    if not (CARPETA_GRABACIONES / cuerpo.archivo).is_file():
        raise HTTPException(status_code=404, detail="No existe la grabación")
    tareas.add_task(procesar, llamada_id, {"categoria": cuerpo.categoria, "duracion_s": cuerpo.duracion_s})
    return {"ok": True}


@app.get("/revision/{llamada_id}/audio")
async def escuchar(llamada_id: str, tareas: BackgroundTasks, v: int = 0, f: str = ""):
    _validar_id(llamada_id)
    if not _token() or not hmac.compare_digest(f.encode(), firma(llamada_id, v).encode()):
        raise HTTPException(status_code=401, detail="Enlace inválido")
    if v < time.time():
        raise HTTPException(status_code=410, detail="El enlace venció")
    ruta = CARPETA_REVISION / "pendientes" / llamada_id / f"audio{EXT}"
    if not ruta.is_file():
        raise HTTPException(status_code=404, detail="Ya fue revisado o no existe")
    # FileResponse (y no los bytes) porque el iPhone pide el audio por pedazos.
    audio = abrir(ruta)
    copia = tempfile.NamedTemporaryFile(dir=TEMPORAL, suffix=".wav", delete=False)
    tareas.add_task(os.unlink, copia.name)
    with copia:
        copia.write(audio)
    return FileResponse(copia.name, media_type="audio/wav", headers={"Cache-Control": "no-store"},
                        background=tareas)


@app.post("/revision/{llamada_id}")
async def revisar(llamada_id: str, cuerpo: Veredicto, x_token: str | None = Header(default=None)):
    _autorizar(x_token)
    _validar_id(llamada_id)
    destinos = {"aprobar": "aprobados", "descartar": "descartados"}
    if cuerpo.decision not in destinos:
        raise HTTPException(status_code=400, detail="decision debe ser 'aprobar' o 'descartar'")
    origen = CARPETA_REVISION / "pendientes" / llamada_id
    if not origen.is_dir():
        raise HTTPException(status_code=404, detail="No está pendiente")
    if cuerpo.decision == "descartar":
        shutil.rmtree(origen)
        return {"ok": True, "estado": "descartados"}
    destino = CARPETA_REVISION / destinos[cuerpo.decision]
    destino.mkdir(parents=True, exist_ok=True)
    shutil.move(str(origen), str(destino / llamada_id))
    return {"ok": True, "estado": destinos[cuerpo.decision]}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("POSTLLAMADA_PUERTO", "8090")))
