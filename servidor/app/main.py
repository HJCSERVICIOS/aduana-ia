"""Arranque del servidor Aduana IA.

- Ranuras de llamada: cada una espera una llamada, la atiende y vuelve a empezar.
- API HTTP: recibe la decisión del titular (Sí/No) desde n8n o la app, y la
  configuración (personaje, picardía, modos) desde la app.
"""

from __future__ import annotations

import asyncio
import hmac

import uvicorn
from fastapi import FastAPI, Header, HTTPException
from loguru import logger
from pydantic import BaseModel

from .almacen import crear_almacen, normalizar
from .avisos import Avisos, decisiones
from .config import TOPE_MINUTOS_TROLEO, config
from .correlacion import correlador

MAX_ELEMENTOS_LISTA = 500
from .llamada import atender_una_llamada
from .personajes import PERSONAJES

api = FastAPI(title="Aduana IA")


def _autorizar(token: str | None):
    esperado = config.api_token
    if not esperado or not token or not hmac.compare_digest(token, esperado):
        raise HTTPException(status_code=401, detail="Token inválido")


class Rechazo(BaseModel):
    numero: str = ""  # "" si era número oculto


class Decision(BaseModel):
    decision: str  # "si" | "no"


class Ajustes(BaseModel):
    personaje: str | None = None
    nivel_picardia: int | None = None
    trolear_cobranza: bool | None = None
    trolear_spam: bool | None = None
    minutos_max_troleo: float | None = None
    lista_blanca: list[str] | None = None
    lista_negra: list[str] | None = None
    palabras_permitidas: list[str] | None = None
    palabras_bloqueadas: list[str] | None = None


@api.get("/salud")
async def salud():
    return {"ok": True}


@api.post("/decision/{llamada_id}")
async def decision(llamada_id: str, cuerpo: Decision, x_token: str | None = Header(default=None)):
    _autorizar(x_token)
    d = cuerpo.decision.strip().lower()
    if d not in ("si", "no"):
        raise HTTPException(status_code=400, detail="decision debe ser 'si' o 'no'")
    if not decisiones.resolver(llamada_id, d):
        raise HTTPException(status_code=404, detail="La llamada ya no está en espera")
    return {"ok": True}


@api.post("/rechazo")
async def rechazo(cuerpo: Rechazo, x_token: str | None = Header(default=None)):
    """Plan B: la app avisa "rechacé este número". La hora la pone el servidor."""
    _autorizar(x_token)
    if len(cuerpo.numero) > 30:
        raise HTTPException(status_code=400, detail="numero demasiado largo")
    # MVP: un solo usuario por token. Con varios usuarios, el token identifica a cada uno.
    correlador.registrar_rechazo(config.titular_id, cuerpo.numero)
    return {"ok": True}


@api.get("/ajustes")
async def ver_ajustes(x_token: str | None = Header(default=None)):
    _autorizar(x_token)
    return {k: getattr(config, k) for k in Ajustes.model_fields} | {"personajes": list(PERSONAJES)}


@api.post("/ajustes")
async def cambiar_ajustes(cuerpo: Ajustes, x_token: str | None = Header(default=None)):
    """Los cambios valen desde la siguiente llamada."""
    _autorizar(x_token)
    cambios = cuerpo.model_dump(exclude_none=True)
    if "personaje" in cambios and cambios["personaje"] not in PERSONAJES:
        raise HTTPException(status_code=400, detail=f"Personaje desconocido. Opciones: {list(PERSONAJES)}")
    if "nivel_picardia" in cambios and cambios["nivel_picardia"] not in (0, 1):
        raise HTTPException(status_code=400, detail="nivel_picardia debe ser 0 o 1")
    if "minutos_max_troleo" in cambios and not 0 < cambios["minutos_max_troleo"] <= TOPE_MINUTOS_TROLEO:
        raise HTTPException(status_code=400, detail=f"minutos_max_troleo debe estar entre 0 y {TOPE_MINUTOS_TROLEO}")
    for lista in ("lista_blanca", "lista_negra", "palabras_permitidas", "palabras_bloqueadas"):
        if lista in cambios and len(cambios[lista]) > MAX_ELEMENTOS_LISTA:
            raise HTTPException(status_code=400, detail=f"{lista}: máximo {MAX_ELEMENTOS_LISTA} elementos")
    for k, v in cambios.items():
        setattr(config, k, v)
    return {"ok": True, "cambios": cambios}


async def bucle_ranura(ranura: int, almacen, avisos: Avisos):
    while True:
        try:
            await atender_una_llamada(config, almacen, avisos, ranura)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.exception(f"Ranura {ranura} falló: {e}")
            await asyncio.sleep(3)


async def principal():
    if not config.google_api_key:
        raise SystemExit("Falta GOOGLE_API_KEY en el .env")
    if not config.api_token:
        logger.warning("API_TOKEN vacío: la API rechazará todas las decisiones y ajustes.")
    almacen = crear_almacen(config.supabase_url, config.supabase_key)
    if config.telefono_titular:
        correlador.telefonos[normalizar(config.telefono_titular)] = config.titular_id
    avisos = Avisos(config.n8n_webhook)
    servidor = uvicorn.Server(uvicorn.Config(api, host=config.api_host, port=config.api_puerto, log_level="info"))
    ranuras = [bucle_ranura(i, almacen, avisos) for i in range(config.llamadas_simultaneas)]
    await asyncio.gather(servidor.serve(), *ranuras)


if __name__ == "__main__":
    asyncio.run(principal())
