"""Rutas de la app de Secretaria VIP (APK fuera de Play Store). Ver docs/seguridad-apk.md.

Públicas (sin llave):
- GET  /app/descargar           página con el botón de descarga y la guía «instalar apps desconocidas»
- GET  /app/secretaria-vip.apk  el archivo (solo por HTTPS; por WhatsApp va ESTE enlace, nunca el archivo)
- GET  /app/version             qué versión es la última, su sha256 y la huella de nuestra firma
- POST /app/codigo              pide el código por WhatsApp
- POST /app/entrar              cambia el código por una llave de sesión

Con llave (cabecera Authorization: Bearer <llave>):
- GET  /app/yo                  quién soy (prueba de que la sesión sirve)
- POST /app/salir               cierra esta sesión
- POST /app/salir-de-todo       cierra todas (celular perdido)
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from app.almacen import normalizar
from app.config import config

from .acceso_app import Accesos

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
        return {"cliente_id": f.cliente_id, "nombre": f.nombre or f.negocio, "plan": f.plan}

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
