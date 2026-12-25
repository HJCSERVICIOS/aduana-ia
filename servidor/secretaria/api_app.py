"""Rutas de la app de Secretaria VIP (APK fuera de Play Store). Ver docs/seguridad-apk.md.

Públicas (sin llave):
- GET  /app/descargar           página con el botón de descarga y la guía «instalar apps desconocidas»
- GET  /app/secretaria-vip.apk  el archivo (solo por HTTPS; por WhatsApp va ESTE enlace, nunca el archivo)
- GET  /app/version             qué versión es la última, su sha256 y la huella de nuestra firma
- GET  /app/privacidad, /app/terminos y /app/contrato-encargo.pdf   documentos legales (legal.py)
- POST /app/codigo              pide el código por WhatsApp
- POST /app/entrar              cambia el código por una llave de sesión

Con llave (cabecera Authorization: Bearer <llave>):
- GET  /app/yo                  quién soy (prueba de que la sesión sirve)
- POST /app/salir               cierra esta sesión
- POST /app/salir-de-todo       cierra todas (celular perdido)
- GET  /app/activacion          «secretaria + nombre» y la lista de modelos de voz (sha256) para bajar
- POST /app/nombre-asistente    cambia el nombre de su secretaria desde la app
- POST /app/orden               la orden que dijo después de «Secretaria Laura» (ya en texto, por Whisper)

Pública: GET /app/modelos/<archivo>  modelos de voz (Vosk + Silero VAD + Whisper) que la app baja la primera vez.
Los pone herramientas/bajar_modelos_voz.sh en DESCARGAS_DIR/modelos/ junto con modelos.json.

/app/activar y /app/desafiliar están en app_activacion.py.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from app.almacen import normalizar
from app.config import config

from . import activacion as afiliacion
from . import asistente, legal
from .acceso_app import Accesos
from .libreta import LIMA

APK = "secretaria-vip.apk"
TIPO_APK = "application/vnd.android.package-archive"
PAGINA = Path(__file__).with_name("descarga.html")
SIN_CACHE = {"Cache-Control": "no-store"}


class PedirCodigo(BaseModel):
    celular: str


class Entrar(BaseModel):
    celular: str
    codigo: str
    equipo: str = ""   # "Samsung A15" (para que el cliente vea sus sesiones)
    acepto: bool = False   # marcó la casilla de los Términos y la Política de Privacidad (obligatoria al activar)


class NombreAsistente(BaseModel):
    nombre: str


class OrdenApp(BaseModel):
    texto: str


MAX_ORDEN = 1000          # caracteres: una orden dicha cabe de sobra
_ARCHIVO_MODELO = re.compile(r"[a-z0-9][a-z0-9._-]{0,80}\.(onnx|txt|zip)")


def _celular(texto: str) -> str:
    n = normalizar(texto)
    if not re.fullmatch(r"9\d{8}", n):
        raise HTTPException(400, "Escriba su celular de 9 dígitos")
    return n


def crear_router(estado: dict) -> APIRouter:
    r = APIRouter(prefix="/app")
    accesos = estado.setdefault("accesos", Accesos(config.app_pimienta) if config.app_pimienta else Accesos())
    carpeta = Path(config.descargas_dir)

    def libreta():
        if estado.get("libreta") is None:
            raise HTTPException(503, "Secretaria apagada")
        return estado["libreta"]

    def sesion(authorization: str | None):
        llave = (authorization or "").removeprefix("Bearer ").strip()
        s = accesos.sesion(llave)
        if not s:
            raise HTTPException(401, "Vuelva a entrar con su celular")
        return s, llave

    @r.get("/descargar")
    async def pagina_descarga():
        return HTMLResponse(PAGINA.read_text(encoding="utf-8"), headers=SIN_CACHE)

    @r.get(f"/{APK}")
    async def archivo_apk():
        ruta = carpeta / APK
        if not ruta.is_file():
            raise HTTPException(404, "Todavía no hay versión publicada")
        return FileResponse(ruta, media_type=TIPO_APK, filename=APK, headers=SIN_CACHE)

    def documento(archivo: str, tipo: str):
        async def abrir():
            return FileResponse(legal.CARPETA / archivo, media_type=tipo, headers={"Cache-Control": "no-cache"})
        return abrir

    for archivo in ("privacidad.html", "terminos.html"):
        for ruta in (archivo, archivo.removesuffix(".html")):
            r.get(f"/{ruta}")(documento(archivo, "text/html; charset=utf-8"))
    r.get("/contrato-encargo.pdf")(documento("contrato-encargo.pdf", "application/pdf"))

    @r.get("/version")
    async def version():
        ruta = carpeta / "version.json"
        if not ruta.is_file():
            raise HTTPException(404, "Todavía no hay versión publicada")
        return json.loads(ruta.read_text(encoding="utf-8"))

    @r.post("/codigo")
    async def pedir_codigo(cuerpo: PedirCodigo, req: Request):
        cel = _celular(cuerpo.celular)
        ficha = next((f for f in await libreta().todas_las_fichas() if normalizar(f.movil) == cel), None)
        ip = req.client.host if req.client else ""
        codigo = accesos.pedir_codigo(cel, ficha.cliente_id if ficha else None, ip)
        if codigo and estado.get("avisos"):
            # n8n lo manda con la plantilla de AUTENTICACIÓN de Meta (botón «copiar código»).
            await estado["avisos"].enviar("app_codigo", {"celular": cel, "codigo": codigo})
        # Misma respuesta siempre: no revela quién es cliente.
        return {"ok": True, "mensaje": "Si su número está registrado, le llegará un código por WhatsApp."}

    @r.post("/entrar")
    async def entrar(cuerpo: Entrar):
        res = accesos.entrar(_celular(cuerpo.celular), cuerpo.codigo, cuerpo.equipo)
        if not res:
            raise HTTPException(401, "Código incorrecto o vencido. Pida otro.")
        llave, s = res
        return {"llave": llave, "vence": s.vence.isoformat(), "cliente_id": s.cliente_id}

    @r.get("/yo")
    async def yo(authorization: str | None = Header(default=None)):
        s, _ = sesion(authorization)
        f = await libreta().ficha(s.cliente_id)
        if not f:
            raise HTTPException(404)
        return {"cliente_id": f.cliente_id, "nombre": f.nombre or f.negocio, "plan": f.plan,
                "estado": afiliacion.estado(f, datetime.now(LIMA))}

    def modelos() -> list[dict]:
        ruta = carpeta / "modelos" / "modelos.json"
        if not ruta.is_file():
            return []
        return json.loads(ruta.read_text(encoding="utf-8")).get("archivos", [])

    @r.get("/modelos/{archivo}")
    async def modelo(archivo: str):
        # Solo los archivos de la lista (nada de «../»): la app verifica el sha256 antes de usarlos.
        if not _ARCHIVO_MODELO.fullmatch(archivo) or archivo not in {m["archivo"] for m in modelos()}:
            raise HTTPException(404)
        return FileResponse(carpeta / "modelos" / archivo, media_type="application/octet-stream")

    @r.get("/activacion")
    async def activacion(authorization: str | None = Header(default=None)):
        s, _ = sesion(authorization)
        f = await libreta().ficha(s.cliente_id)
        if not f:
            raise HTTPException(404)
        return {**asistente.activacion(f), "modelos": modelos()}

    @r.post("/nombre-asistente")
    async def nombre_asistente(cuerpo: NombreAsistente, authorization: str | None = Header(default=None)):
        s, _ = sesion(authorization)
        lib = libreta()
        f = await lib.ficha(s.cliente_id)
        if not f:
            raise HTTPException(404)
        n = asistente.leer_nombre(cuerpo.nombre[:60])
        if not n:
            raise HTTPException(400, "Escriba solo el nombre, por ejemplo: Laura")
        dicho = asistente.poner_nombre(f, n)
        await lib.guardar_ficha(f)
        return {**asistente.activacion(f), "respuesta": dicho}

    @r.post("/orden")
    async def orden(cuerpo: OrdenApp, authorization: str | None = Header(default=None)):
        # El cliente_id sale de la SESIÓN, nunca del cuerpo (que nadie dé órdenes a la secretaria de otro).
        s, _ = sesion(authorization)
        texto = " ".join(cuerpo.texto.split())[:MAX_ORDEN]
        if not texto:
            raise HTTPException(400, "No escuché ninguna orden")
        f = await libreta().ficha(s.cliente_id)
        if not f:
            raise HTTPException(404)
        if afiliacion.por_pagar(f):
            raise HTTPException(403, "Su Secretaria VIP no está activa")
        procesar = estado.get("orden_del_jefe")
        if procesar is None:
            raise HTTPException(503, "Secretaria apagada")
        return await procesar(f, texto)

    @r.post("/salir")
    async def salir(authorization: str | None = Header(default=None)):
        _, llave = sesion(authorization)
        accesos.salir(llave)
        return {"ok": True}

    @r.post("/salir-de-todo")
    async def salir_de_todo(authorization: str | None = Header(default=None)):
        s, _ = sesion(authorization)
        return {"ok": True, "cerradas": accesos.cerrar_todas(s.cliente_id)}

    return r
