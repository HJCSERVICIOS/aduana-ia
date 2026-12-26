"""Arranque del servidor Aduana IA.

- Ranuras de llamada: cada una espera una llamada, la atiende y vuelve a empezar.
- API HTTP: recibe la decisión del titular (Sí/No) desde n8n o la app, y la
  configuración (personaje, picardía, modos) desde la app.
"""

from __future__ import annotations

import asyncio
import hmac
import sys
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import uvicorn
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse
from loguru import logger
from pydantic import BaseModel, Field, StrictBool

from comun import grabaciones

from .almacen import crear_almacen, normalizar
from .avisos import Avisos, decisiones
from .blindaje import Blindaje
from .bromas import TEXTO_ACEPTACION, VERSION_TEXTO, contactos_llamando, mirar_contacto
from .config import TOPE_MINUTOS_TROLEO, config
from .clientes import clientes, crear_almacen_ajustes
from .correlacion import Resultado, correlador
from .emergencias import es_emergencia

MAX_ELEMENTOS_LISTA = 500
from .llamada import atender_una_llamada
from .personajes import PERSONAJES
from .planes import PlanInvalido, crear_almacen_planes, planes
from .portero import Decision as DecisionPortero, Medicion, armar_escena_grabada, decidir, para_playback
from .ventas import VentaInvalida, crear_almacen_ventas, ventas
from .ventas_api import al_fallar, crear_router as router_ventas

from secretaria import minutos as secretaria_minutos
from secretaria.api import crear_router as router_secretaria
from secretaria.api_app import crear_router as router_app
from secretaria.app_activacion import crear_router as router_activacion
from secretaria.vendedor_app import crear_router as router_vender
from secretaria.demo_viva import demos
from secretaria.libreta import crear_libreta
from secretaria.modelos import LlamadaDia
from secretaria.resumen import programador as programador_secretaria
from secretaria.ruteo import es_el_jefe, para_dialplan, rutear

LIMA = ZoneInfo("America/Lima")
LEGAL = Path(__file__).resolve().parents[1] / "legal"
TITULOS_LEGAL = {"terminos": "Términos y Condiciones", "privacidad": "Política de Privacidad"}
api = FastAPI(title="Aduana IA", docs_url=None, redoc_url=None, openapi_url=None)   # sin mapa público de rutas
api.add_middleware(Blindaje)
estado: dict = {"almacen": None, "libreta": None}


def _solo_local(req: Request):
    """Rutas que solo usa Asterisk dentro del VPS (no pasan por Caddy)."""
    if not req.client or req.client.host not in ("127.0.0.1", "::1", "testclient"):
        raise HTTPException(status_code=403, detail="Solo desde el VPS")


def _autorizar(token: str | None):
    if not _igual(token, config.api_token):
        raise HTTPException(status_code=401, detail="Token inválido")


def _igual(dado: str | None, esperado: str) -> bool:
    return bool(esperado and dado) and hmac.compare_digest(dado.encode(), esperado.encode())


def _autorizar_app(token: str | None):
    """Rutas que usa el celular: vale su propia clave (o la maestra, para n8n y soporte)."""
    if not _igual(token, config.app_token):
        _autorizar(token)


def _autorizar_cobro(token: str | None):
    """Encender y apagar planes. Si PLANES_TOKEN repite otra clave, no sirve: la app no debe conocerla."""
    if config.planes_token in (config.api_token, config.app_token) or not _igual(token, config.planes_token):
        raise HTTPException(status_code=401, detail="Token inválido")


async def _cliente(token: str | None) -> dict | None:
    """La cuenta del cliente si el token salió de su código de activación; None si es APP_TOKEN o la maestra."""
    cuenta = await ventas.cuenta_de(token or "")
    if cuenta is None:
        _autorizar_app(token)
    return cuenta


async def _usuario(token: str | None) -> str:
    cuenta = await _cliente(token)
    return cuenta["usuario_id"] if cuenta else config.titular_id


async def _estado_plan(cuenta: dict | None) -> dict:
    return await rutas_ventas.ver_cliente(cuenta) if cuenta else await planes.estado(config.titular_id)


def _legal(clave: str, ext: str) -> FileResponse:
    """Términos y Política de Privacidad: públicos, los piden Google Play y Apple."""
    if ext == "pdf":
        return FileResponse(LEGAL / f"{clave}.pdf", media_type="application/pdf",
                            filename=f"{TITULOS_LEGAL[clave]} - Aduana IA.pdf")
    if ext != "html":
        raise HTTPException(status_code=404)
    return FileResponse(LEGAL / f"{clave}.html", media_type="text/html; charset=utf-8")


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
    celular: str = Field(max_length=30)  # quién tocó el botón en WhatsApp


class EleccionPlan(BaseModel):
    plan: str
    acepta_reglas: bool = False


class PagoConfirmado(BaseModel):
    usuario_id: str
    plan: str
    vence: datetime
    operacion: str = Field(min_length=6, max_length=200)  # id del pago: enciende un solo plan
    monto: float = Field(gt=0, lt=10000)                  # soles que pagó, con IGV


class PagoAnulado(BaseModel):
    operacion: str = Field(min_length=6, max_length=200)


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


@api.get("/terminos")
@api.get("/terminos.{ext}")
async def terminos(ext: str = "html"):
    return _legal("terminos", ext)


@api.get("/privacidad")
@api.get("/privacidad.{ext}")
async def privacidad(ext: str = "html"):
    return _legal("privacidad", ext)


@api.post("/decision/{llamada_id}")
async def decision(llamada_id: str, cuerpo: Decision, x_token: str | None = Header(default=None)):
    _autorizar(x_token)
    d = cuerpo.decision.strip().lower()
    if d not in ("si", "no"):
        raise HTTPException(status_code=400, detail="decision debe ser 'si' o 'no'")
    if not decisiones.es_de(llamada_id, normalizar(cuerpo.celular)) or not decisiones.resolver(llamada_id, d):
        raise HTTPException(status_code=404, detail="La llamada ya no está en espera")
    return {"ok": True}


@api.post("/rechazo")
async def rechazo(cuerpo: Rechazo, x_token: str | None = Header(default=None)):
    """Plan B: la app avisa "rechacé este número". La hora la pone el servidor."""
    usuario = await _usuario(x_token)
    if len(cuerpo.numero) > 30:
        raise HTTPException(status_code=400, detail="numero demasiado largo")
    correlador.registrar_rechazo(usuario, cuerpo.numero)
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
    usuario = await _usuario(x_token)
    if len(cuerpo.numero) > 30:
        raise HTTPException(status_code=400, detail="numero demasiado largo")
    contactos_llamando.avisar(usuario, cuerpo.numero)
    return {"ok": True}


@api.post("/bromas/aceptar")
async def aceptar_broma(cuerpo: AceptarBroma, x_token: str | None = Header(default=None)):
    """El suscriptor acepta la responsabilidad de la broma a UN contacto."""
    usuario = await _usuario(x_token)
    if not cuerpo.acepto:
        raise HTTPException(status_code=400, detail="Sin aceptar la responsabilidad no se puede hacer la broma")
    if cuerpo.version != VERSION_TEXTO:
        raise HTTPException(status_code=409, detail="El texto de aceptación cambió: actualiza la app y acepta de nuevo")
    numero = _numero_de_contacto(cuerpo.numero)
    if es_emergencia(numero, config.emergencias):
        raise HTTPException(status_code=400, detail="A un número de emergencia no se le hacen bromas")
    if not await planes.elige_numeros(usuario):
        raise HTTPException(status_code=403, detail="Elegir a quién hacerle una broma es del plan Full")
    try:
        await estado["almacen"].aceptar_broma(usuario, numero, VERSION_TEXTO, TEXTO_ACEPTACION)
    except Exception as e:
        logger.error(f"No se guardó la aceptación de broma: {e}")
        raise HTTPException(status_code=503, detail="No se pudo guardar tu aceptación; intenta de nuevo")
    return {"ok": True}


@api.post("/bromas/quitar")
async def quitar_broma(cuerpo: NumeroContacto, x_token: str | None = Header(default=None)):
    usuario = await _usuario(x_token)
    try:
        await estado["almacen"].quitar_broma(usuario, _numero_de_contacto(cuerpo.numero))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"No se quitó la broma: {e}")
        raise HTTPException(status_code=503, detail="No se pudo quitar la broma; intenta de nuevo")
    return {"ok": True}


@api.get("/saludo", response_class=PlainTextResponse)
async def saludo(req: Request, numero: str = "", diversion: str = "", history: str = "", negocio: str = "",
                 llamada: str = ""):
    """Qué suena al contestar: "alo" (abuelito) o "silencio" si el dueño del número tiene
    solo Secretaria VIP (ahí no debe oírse a los abuelitos; el portero escucha callado).
    negocio=secretaria: llamaron al número propio de Secretaria VIP: nunca suenan los abuelitos."""
    _solo_local(req)
    if negocio == "secretaria":
        return "silencio"
    if estado.get("libreta") is None:
        return "alo"
    sus = await clientes.identificar(llamada, normalizar(numero), diversion, history)
    ficha = await estado["libreta"].ficha(sus.usuario_id) if sus.usuario_id else None
    if ficha and ficha.tiene("secretaria") and not ficha.tiene("aduana"):
        return "silencio"
    return "alo"


async def _ficha_numero_secretaria(numero: str):
    """Llamaron directo al número de Secretaria VIP sin desvío reconocido: el profesional que
    llama desde su celular (configuración u órdenes) o, si no, la ficha de demostración."""
    for f in await estado["libreta"].todas_las_fichas():
        if f.tiene("secretaria") and es_el_jefe(f, numero):
            return f
    if config.secretaria_demo_cliente:
        return await estado["libreta"].ficha(config.secretaria_demo_cliente)
    return None


async def _decidir_portero(numero: str, medicion: Medicion, diversion: str, history: str, negocio: str = "",
                           llamada: str = ""):
    """Qué toca hacer con la llamada. Solo consulta: no descuenta ni avisa nada.
    negocio: "secretaria" si llamaron al número de Secretaria VIP (lo marca el dialplan)."""
    if negocio == "secretaria":
        sus = await correlador.de_llamada(llamada, numero, diversion, history)
        usuario = sus.usuario_id or config.titular_id
    else:
        sus = await clientes.identificar(llamada, numero, diversion, history)
        usuario = sus.usuario_id
        if not usuario:
            return DecisionPortero("colgar", "no se sabe de qué cliente es"), None, sus, None
    ajustes = await clientes.ajustes(usuario)
    reportes = 0
    if estado["almacen"] is not None:
        reportes = (await estado["almacen"].reputacion(numero, usuario)).reportes_spam
    broma, es_contacto = await mirar_contacto(estado["almacen"], usuario, numero)
    d = decidir(
        numero, medicion,
        emergencias=config.emergencias, lista_blanca=ajustes["lista_blanca"],
        lista_negra=ajustes["lista_negra"], reportes_spam=reportes,
        troleo=await planes.troleo(usuario), broma=broma, contacto=es_contacto,
    )
    # Secretaria VIP: si el dueño del número la tiene, la persona real va con ella.
    ficha = saldo = None
    if estado["libreta"] is not None:
        ficha = await estado["libreta"].ficha(usuario)
        if negocio == "secretaria" and not (ficha and ficha.tiene("secretaria")):
            ficha = await _ficha_numero_secretaria(numero)
        if ficha:
            saldo = await secretaria_minutos.saldo(estado["libreta"], ficha)
    d = rutear(d, ficha, saldo, numero, datetime.now(ZoneInfo("America/Lima")))
    if negocio == "secretaria" and not (ficha and ficha.tiene("secretaria")) and d.accion != "pasar":
        # Número de Secretaria VIP sin cliente detrás: no lo atiende Aduana (son dos negocios).
        d = DecisionPortero("colgar", "número de Secretaria VIP sin cliente reconocido")
    if negocio == "secretaria" and d.accion == "pasar":
        # /cliente/movil responde con quien quede anotado en la llamada: el profesional de esa ficha.
        correlador.recordar(llamada, Resultado(ficha.cliente_id if ficha else usuario, sus.metodo))
    return d, ficha, sus, usuario


@api.get("/aviso", response_class=PlainTextResponse)
async def aviso(req: Request, numero: str = "", diversion: str = "", history: str = "", negocio: str = "",
                llamada: str = ""):
    """Con qué frase se avisa que la llamada se graba: "abuelos" si, al hablar quien llama,
    lo atenderían los abuelitos grabados; "general" en todas las demás."""
    _solo_local(req)
    d, *_ = await _decidir_portero(normalizar(numero), Medicion(hablo=True), diversion, history, negocio, llamada)
    return "abuelos" if d.accion == "grabado" else "general"


@api.get("/portero", response_class=PlainTextResponse)
async def portero(req: Request, numero: str = "", hablo: int = 0, ms: int = 0,
                  diversion: str = "", history: str = "", negocio: str = "", llamada: str = ""):
    """Lo llama el dialplan con CURL(). Responde una palabra: pasar|colgar|ia|grabado.
    negocio: "secretaria" si llamaron al número de Secretaria VIP; vacío = número de Aduana."""
    _solo_local(req)
    numero = normalizar(numero)
    if config.secretaria_ranuras and estado["libreta"] is not None and demos.de_celular(numero) \
            and not (await correlador.de_llamada(llamada, numero, diversion, history)).usuario_id:
        demo = demos.entra_llamada(numero, estado.get("avisos"))   # el cliente prueba la demo del vendedor
        if demo:
            logger.info(f"Portero {numero} → demostración de Secretaria VIP")
            return f"secretaria/{demo}"
    d, ficha, sus, usuario = await _decidir_portero(
        numero, Medicion(hablo=bool(hablo), ms_hasta_frase=ms), diversion, history, negocio, llamada)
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
    if d.accion == "grabado" and await planes.tomar(usuario) == "colgar":
        d = replace(d, accion="colgar", motivo="spam conocido: sin troleadas en su plan")
    (logger.info if usuario else logger.warning)(
        f"Portero {numero or 'oculto'} para {usuario or '¿?'} → {d.accion} ({d.motivo}; suscriptor {sus.metodo})")
    return para_dialplan(d, ficha)


@api.get("/cliente/movil", response_class=PlainTextResponse)
async def movil_del_cliente(req: Request, llamada: str = ""):
    """A qué celular se pasa ESTA llamada. Lo pide el dialplan justo antes de marcar.
    "ninguno" = no se sabe de quién es: no se marca a nadie."""
    _solo_local(req)
    sus = correlador.recordada(llamada)
    if not sus or not sus.usuario_id:
        return "ninguno"
    movil = clientes.movil(sus.usuario_id)
    if not movil and estado["libreta"] is not None:   # profesional de Secretaria VIP (emergencias)
        ficha = await estado["libreta"].ficha(sus.usuario_id)
        movil = normalizar(ficha.movil) if ficha else ""
    return movil or "ninguno"


@api.get("/escena", response_class=PlainTextResponse)
async def escena(req: Request, tema: str = ""):
    """Lista de audios de los abuelitos para Playback()."""
    _solo_local(req)
    return para_playback(armar_escena_grabada())


@api.get("/ajustes")
async def ver_ajustes(x_token: str | None = Header(default=None)):
    return await clientes.ajustes(await _usuario(x_token)) | {"personajes": list(PERSONAJES)}


@api.post("/ajustes")
async def cambiar_ajustes(cuerpo: Ajustes, x_token: str | None = Header(default=None)):
    """Los cambios valen desde la siguiente llamada, y solo para quien los hace."""
    usuario = await _usuario(x_token)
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
    for lista in ("lista_blanca", "lista_negra"):
        if lista in cambios:
            cambios[lista] = [n for n in map(normalizar, cambios[lista]) if n]
    try:
        await clientes.cambiar(usuario, cambios)
    except httpx.HTTPError as e:
        logger.error(f"No se guardaron los ajustes de {usuario}: {e}")
        raise HTTPException(status_code=503, detail="No se pudieron guardar tus ajustes; intenta de nuevo")
    return {"ok": True, "cambios": cambios}


@api.get("/plan")
async def ver_plan(x_token: str | None = Header(default=None)):
    return await _estado_plan(await _cliente(x_token))


@api.post("/plan")
async def elegir_plan(cuerpo: EleccionPlan, x_token: str | None = Header(default=None)):
    """La app elige. Un plan pagado queda pendiente: aquí nunca se enciende."""
    cuenta = await _cliente(x_token)
    try:
        await planes.elegir(cuenta["usuario_id"] if cuenta else config.titular_id, cuerpo.plan, cuerpo.acepta_reglas)
    except PlanInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    return await _estado_plan(cuenta)


@api.post("/plan/activar")
async def activar_plan(cuerpo: PagoConfirmado, x_token_planes: str | None = Header(default=None)):
    """Pago confirmado. Pide PLANES_TOKEN; el API_TOKEN de la app aquí no sirve."""
    _autorizar_cobro(x_token_planes)
    try:
        await planes.activar(cuerpo.usuario_id, cuerpo.plan, cuerpo.vence, cuerpo.operacion, cuerpo.monto)
    except PlanInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    logger.info(f"Plan {cuerpo.plan} activado para {cuerpo.usuario_id}")
    return await planes.estado(cuerpo.usuario_id)


@api.post("/plan/anular")
async def anular_pago(cuerpo: PagoAnulado, x_token_planes: str | None = Header(default=None)):
    """Devolución o contracargo: apaga el plan que encendió ese pago. Pide PLANES_TOKEN."""
    _autorizar_cobro(x_token_planes)
    try:
        usuario = await planes.anular(cuerpo.operacion)
    except PlanInvalido as e:
        raise HTTPException(status_code=404, detail=str(e))
    logger.info(f"Pago anulado: se revisó el plan de {usuario}")
    return {"usuario_id": usuario, **await planes.estado(usuario)}


api.include_router(router_secretaria(estado, _autorizar, _solo_local))
api.include_router(router_vender(estado))   # demo y ventas de Secretaria VIP: /vender
api.include_router(router_app(estado))
api.include_router(router_activacion(estado))   # /app/activar y /app/desafiliar
rutas_ventas = router_ventas(estado)
api.include_router(rutas_ventas)
api.add_exception_handler(VentaInvalida, al_fallar)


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


async def limpiar_grabaciones(almacen):
    """Cifra lo que haya quedado sin cifrar y borra lo vencido, al arrancar y una vez al día."""
    while True:
        try:
            carpeta = config.carpeta_grabaciones
            cifradas = await asyncio.to_thread(grabaciones.cifrar_sueltas, carpeta)
            borradas = await asyncio.to_thread(grabaciones.borrar_viejas, carpeta, grabaciones.dias())
            filas = await almacen.borrar_viejas(grabaciones.dias(), grabaciones.dias_evidencia())
            logger.info(f"Limpieza de grabaciones: {cifradas} cifradas, {borradas} archivos y {filas} registros borrados")
        except Exception as e:
            logger.error(f"Falló la limpieza de grabaciones (se reintenta mañana): {e}")
        await asyncio.sleep(24 * 3600)


async def principal():
    # Sin «diagnose»: ante un error, loguru escribiría el valor de cada variable (recados, celulares, códigos).
    logger.remove()
    logger.add(sys.stderr, diagnose=False)
    if not config.google_api_key:
        raise SystemExit("Falta GOOGLE_API_KEY en el .env")
    if not config.api_token:
        logger.warning("API_TOKEN vacío: la API rechazará todas las decisiones y ajustes.")
    for problema in config.revisar_claves():
        logger.warning(f"SEGURIDAD: {problema}")
    almacen = crear_almacen(config.supabase_url, config.supabase_key)
    estado["almacen"] = almacen
    planes.almacen = crear_almacen_planes(config.supabase_url, config.supabase_key, config.planes_guardado)
    ventas.almacen = crear_almacen_ventas(config.supabase_url, config.supabase_key, config.ventas_guardado)
    clientes.almacen = crear_almacen_ajustes(config.supabase_url, config.supabase_key, config.ajustes_guardado)
    correlador.telefonos.update(await ventas.telefonos())
    # Con número y ranuras, la demo del vendedor ofrece llamar de verdad
    estado["demo_real"] = bool(config.secretaria_numero and config.secretaria_ranuras)
    for tel in (config.telefono_titular, config.movil_titular):
        if tel:
            correlador.telefonos[normalizar(tel)] = config.titular_id
    avisos = Avisos(config.n8n_webhook, config.n8n_clave)
    estado["avisos"] = avisos
    servidor = uvicorn.Server(uvicorn.Config(api, host=config.api_host, port=config.api_puerto, log_level="info",
                                            # las direcciones llevan claves y celulares: no van al registro
                                            access_log=False, forwarded_allow_ips=config.proxy_confiable))
    ranuras = [bucle_ranura(i, almacen, avisos) for i in range(config.llamadas_simultaneas)]
    if config.abuelos_ranuras > 0:
        from .abuelos import atender_una_llamada as atender_abuelos
        ranuras += [bucle_ranura(200 + i, almacen, avisos, atender_abuelos) for i in range(config.abuelos_ranuras)]
    if config.secretaria_ranuras > 0:
        from secretaria.llamada import atender_una_llamada as atender_secretaria
        estado["libreta"] = crear_libreta(config.secretaria_supabase_url, config.secretaria_supabase_key,
                                          config.secretaria_fichas, config.secretaria_guardado)
        from secretaria.arranque import exigir
        exigir(config, estado["libreta"])   # con clientes reales no se enciende a medio proteger
        ranuras += [bucle_ranura(i, estado["libreta"], avisos, atender_secretaria)
                    for i in range(config.secretaria_ranuras)]
        # Ranuras con voz de hombre para quienes eligieron «secretario» (Héctor 23:41)
        from functools import partial
        ranuras += [bucle_ranura(100 + i, estado["libreta"], avisos, partial(atender_secretaria, hombre=True))
                    for i in range(config.secretario_ranuras)]
        ranuras.append(programador_secretaria(estado["libreta"], avisos))
        from secretaria.retencion import programador as borrado_automatico
        ranuras.append(borrado_automatico(estado["libreta"], estado))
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
    await asyncio.gather(servidor.serve(), limpiar_grabaciones(almacen), *ranuras)


if __name__ == "__main__":
    asyncio.run(principal())
