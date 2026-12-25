"""Arranque del servidor Aduana IA.

- Ranuras de llamada: cada una espera una llamada, la atiende y vuelve a empezar.
- API HTTP: recibe la decisión del titular (Sí/No) desde n8n o la app, y la
  configuración (personaje, picardía, modos) desde la app.
"""

from __future__ import annotations

import asyncio
import hmac

import httpx
from datetime import datetime
from zoneinfo import ZoneInfo

import uvicorn
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import PlainTextResponse
from loguru import logger
from pydantic import BaseModel, StrictBool

from .almacen import crear_almacen, normalizar
from .avisos import Avisos, decisiones
from .bromas import TEXTO_ACEPTACION, VERSION_TEXTO, broma_permitida, contactos_llamando
from .config import TOPE_MINUTOS_TROLEO, config
from .correlacion import correlador
from .emergencias import es_emergencia

MAX_ELEMENTOS_LISTA = 500
from .llamada import atender_una_llamada
from .personajes import PERSONAJES
from .portero import Medicion, armar_escena_grabada, contador_troleos, decidir, para_playback

from secretaria import minutos as secretaria_minutos
from secretaria.api import crear_router as router_secretaria
from secretaria.api_app import crear_router as router_app
from secretaria.libreta import crear_libreta
from secretaria.modelos import LlamadaDia
from secretaria.resumen import programador as programador_secretaria
from secretaria.ruteo import para_dialplan, rutear

LIMA = ZoneInfo("America/Lima")
api = FastAPI(title="Aduana IA")
estado: dict = {"almacen": None, "libreta": None}


def _solo_local(req: Request):
    """Rutas que solo usa Asterisk dentro del VPS (no pasan por Caddy)."""
    if not req.client or req.client.host not in ("127.0.0.1", "::1", "testclient"):
        raise HTTPException(status_code=403, detail="Solo desde el VPS")


def _autorizar(token: str | None):
    esperado = config.api_token
    if not esperado or not token or not hmac.compare_digest(token, esperado):
        raise HTTPException(status_code=401, detail="Token inválido")


class Rechazo(BaseModel):
    numero: str = ""  # "" si era número oculto


class AceptarBroma(BaseModel):
    numero: str
    acepto: StrictBool  # tiene que ser true: el botón «Acepto la responsabilidad»
    version: str        # versión del texto que se le mostró


class NumeroContacto(BaseModel):
    numero: str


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


def _numero_de_contacto(numero: str) -> str:
    n = normalizar(numero) if len(numero) <= 30 else ""
    if not 6 <= len(n) <= 15:
        raise HTTPException(status_code=400, detail="Número inválido")
    return n


@api.post("/contacto")
async def contacto(cuerpo: NumeroContacto, x_token: str | None = Header(default=None)):
    """La app avisa: el que está llamando es un contacto. Si la llamada se desvía a la
    Aduana (no contestó), no se le trolea salvo broma aceptada. No se guarda en disco."""
    _autorizar(x_token)
    if len(cuerpo.numero) > 30:
        raise HTTPException(status_code=400, detail="numero demasiado largo")
    contactos_llamando.avisar(config.titular_id, cuerpo.numero)
    return {"ok": True}


@api.post("/bromas/aceptar")
async def aceptar_broma(cuerpo: AceptarBroma, x_token: str | None = Header(default=None)):
    """El suscriptor acepta la responsabilidad de la broma a UN contacto."""
    _autorizar(x_token)
    if not cuerpo.acepto:
        raise HTTPException(status_code=400, detail="Sin aceptar la responsabilidad no se puede hacer la broma")
    if cuerpo.version != VERSION_TEXTO:
        raise HTTPException(status_code=409, detail="El texto de aceptación cambió: actualiza la app y acepta de nuevo")
    numero = _numero_de_contacto(cuerpo.numero)
    if es_emergencia(numero, config.emergencias):
        raise HTTPException(status_code=400, detail="A un número de emergencia no se le hacen bromas")
    try:
        await estado["almacen"].aceptar_broma(config.titular_id, numero, VERSION_TEXTO, TEXTO_ACEPTACION)
    except Exception as e:
        logger.error(f"No se guardó la aceptación de broma: {e}")
        raise HTTPException(status_code=503, detail="No se pudo guardar tu aceptación; intenta de nuevo")
    return {"ok": True}


@api.post("/bromas/quitar")
async def quitar_broma(cuerpo: NumeroContacto, x_token: str | None = Header(default=None)):
    _autorizar(x_token)
    try:
        await estado["almacen"].quitar_broma(config.titular_id, _numero_de_contacto(cuerpo.numero))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"No se quitó la broma: {e}")
        raise HTTPException(status_code=503, detail="No se pudo quitar la broma; intenta de nuevo")
    return {"ok": True}


@api.get("/saludo", response_class=PlainTextResponse)
async def saludo(req: Request, numero: str = "", diversion: str = "", history: str = ""):
    """Qué suena al contestar: "alo" (abuelito) o "silencio" si el dueño del número tiene
    solo Secretaria VIP (ahí no debe oírse a los abuelitos; el portero escucha callado)."""
    _solo_local(req)
    if estado.get("libreta") is None:
        return "alo"
    sus = await correlador.resolver(normalizar(numero), diversion, history)
    ficha = await estado["libreta"].ficha(sus.usuario_id or config.titular_id)
    if ficha and ficha.tiene("secretaria") and not ficha.tiene("aduana"):
        return "silencio"
    return "alo"


@api.get("/portero", response_class=PlainTextResponse)
async def portero(req: Request, numero: str = "", hablo: int = 0, ms: int = 0,
                  diversion: str = "", history: str = ""):
    """Lo llama el dialplan con CURL(). Responde una palabra: pasar|colgar|ia|grabado."""
    _solo_local(req)
    numero = normalizar(numero)
    sus = await correlador.resolver(numero, diversion, history)
    usuario = sus.usuario_id or config.titular_id
    reportes = 0
    if estado["almacen"] is not None:
        reportes = (await estado["almacen"].reputacion(numero, usuario)).reportes_spam
    d = decidir(
        numero, Medicion(hablo=bool(hablo), ms_hasta_frase=ms),
        emergencias=config.emergencias, lista_blanca=config.lista_blanca,
        lista_negra=config.lista_negra, reportes_spam=reportes,
        troleos_mes=contador_troleos.usados(usuario),
        broma=await broma_permitida(estado["almacen"], usuario, numero),
        contacto=contactos_llamando.es_contacto(usuario, numero),
    )
    # Secretaria VIP: si el dueño del número la tiene, la persona real va con ella.
    ficha = saldo = None
    if estado["libreta"] is not None:
        ficha = await estado["libreta"].ficha(usuario)
        if ficha:
            saldo = await secretaria_minutos.saldo(estado["libreta"], ficha)
    d = rutear(d, ficha, saldo, numero, datetime.now(ZoneInfo("America/Lima")))
    if ficha and d.accion in ("directo", "buzon", "colgar"):
        # La secretaria registra sus propias llamadas; aquí van las que ella no atiende.
        accion = {"colgar": "spam"}.get(d.accion, d.accion)
        nombre = d.motivo.removeprefix("pase directo: ") if accion == "directo" else ""
        await estado["libreta"].registrar_llamada(LlamadaDia(ficha.cliente_id, datetime.now(LIMA), numero, accion,
                                                             nombre=nombre,
                                                             detalle={"directo": "pasó directo a tu celular",
                                                                      "buzon": "dejó mensaje de voz"}.get(accion, "")))
        if d.accion == "directo" and estado.get("avisos"):
            # El celular verá el número de la central (evita bucles): por WhatsApp le decimos quién es.
            await estado["avisos"].enviar("secretaria_directo", {"cliente_id": ficha.cliente_id, "numero": numero,
                                                                 "quien": d.motivo.removeprefix("pase directo: ")})
    logger.info(f"Portero {numero or 'oculto'} → {d.accion} ({d.motivo}; suscriptor {sus.metodo})")
    return para_dialplan(d, ficha)


@api.get("/escena", response_class=PlainTextResponse)
async def escena(req: Request, tema: str = ""):
    """Lista de audios de los abuelitos para Playback()."""
    _solo_local(req)
    return para_playback(armar_escena_grabada())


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


api.include_router(router_secretaria(estado, _autorizar, _solo_local))
api.include_router(router_app(estado))


async def bucle_ranura(ranura: int, almacen, avisos: Avisos, atender=atender_una_llamada):
    while True:
        try:
            await atender(config, almacen, avisos, ranura)
            # Que el des-registro SIP de la ranura que terminó llegue ANTES que el registro de
            # la nueva (si no, Asterisk borra el contacto recién registrado y no contesta nadie).
            await asyncio.sleep(2)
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
    estado["almacen"] = almacen
    if config.telefono_titular:
        correlador.telefonos[normalizar(config.telefono_titular)] = config.titular_id
    avisos = Avisos(config.n8n_webhook)
    estado["avisos"] = avisos
    servidor = uvicorn.Server(uvicorn.Config(api, host=config.api_host, port=config.api_puerto, log_level="info"))
    ranuras = [bucle_ranura(i, almacen, avisos) for i in range(config.llamadas_simultaneas)]
    if config.abuelos_ranuras > 0:
        from .abuelos import atender_una_llamada as atender_abuelos
        ranuras += [bucle_ranura(200 + i, almacen, avisos, atender_abuelos) for i in range(config.abuelos_ranuras)]
    if config.secretaria_ranuras > 0:
        from secretaria.llamada import atender_una_llamada as atender_secretaria
        estado["libreta"] = crear_libreta(config.supabase_url, config.supabase_key, config.secretaria_fichas,
                                             config.secretaria_guardado)
        ranuras += [bucle_ranura(i, estado["libreta"], avisos, atender_secretaria)
                    for i in range(config.secretaria_ranuras)]
        # Ranuras con voz de hombre para quienes eligieron «secretario» (Héctor 23:41)
        from functools import partial
        ranuras += [bucle_ranura(100 + i, estado["libreta"], avisos, partial(atender_secretaria, hombre=True))
                    for i in range(config.secretario_ranuras)]
        ranuras.append(programador_secretaria(estado["libreta"], avisos))
        from secretaria.whatsapp_meta import Puente, WhatsAppMeta
        meta = WhatsAppMeta.desde_env()
        interno = httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="http://interno",
                                    headers={"x-token": config.api_token}, timeout=120.0)
        from secretaria.marcador import Marcador
        estado["whatsapp"] = Puente(meta, estado["libreta"], interno, central=Marcador(estado["libreta"]).marcar)
        avisos.oyentes.append(estado["whatsapp"].al_aviso)
        logger.info("WhatsApp de la Secretaria: " + ("Meta conectado" if meta.activo else
                                                     "SIN claves de Meta (los avisos no salen)"))
        logger.info(f"Secretaria VIP encendida con {config.secretaria_ranuras} ranuras")
    await asyncio.gather(servidor.serve(), *ranuras)


if __name__ == "__main__":
    asyncio.run(principal())
