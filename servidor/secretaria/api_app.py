"""Rutas de la app de Secretaria VIP (APK fuera de Play Store). Ver docs/seguridad-apk.md.

Públicas (sin llave):
- GET  /app/descargar           página con el botón de descarga y la guía «instalar apps desconocidas»
- GET  /app/secretaria-vip.apk  el archivo (solo por HTTPS; por WhatsApp va ESTE enlace, nunca el archivo)
- GET  /app/version             qué versión es la última, su sha256 y la huella de nuestra firma
- GET  /app/privacidad, /app/terminos y /app/contrato-encargo.pdf   documentos legales (legal.py)
- GET  /app/demo                la Demo 2, con un doctor de ejemplo: la app funcionando (explicada.py)
- POST /app/codigo              pide el código por WhatsApp
- POST /app/entrar              cambia el código por una llave de sesión

Con llave (cabecera Authorization: Bearer <llave>):
- GET  /app/yo                  quién soy (prueba de que la sesión sirve)
- POST /app/salir               cierra esta sesión
- POST /app/salir-de-todo       cierra todas (celular perdido)
- GET  /app/sesiones            en qué celulares está abierta su cuenta
- POST /app/sesiones/cerrar     cierra una de ellas
- POST /app/borrar-cuenta       borra su cuenta y todos sus datos (lo exige Apple)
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

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from app.almacen import normalizar
from app.config import config

from . import activacion as afiliacion
from . import asistente, cuenta, explicada, legal
from .acceso_app import Accesos, BuscadorDeSesiones, _huella
from .libreta import LIMA, BaseNoDisponible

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


class CerrarSesion(BaseModel):
    id: str            # el «id» que da GET /app/sesiones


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

    def sesiones() -> BuscadorDeSesiones:
        return BuscadorDeSesiones(accesos, libreta())

    async def sesion(authorization: str | None):
        llave = (authorization or "").removeprefix("Bearer ").strip()
        try:
            s = await sesiones().buscar(llave)
        except BaseNoDisponible:   # 503 y no 401: un corte de la base no debe sacar a nadie de su app
            raise HTTPException(503, "Estamos con un problema. Intente en un minuto.")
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

    @r.get("/demo")
    async def demo_explicada():
        return HTMLResponse(explicada.pagina_suscriptor(numero=config.secretaria_numero or ""), headers=SIN_CACHE)

    @r.get("/version")
    async def version():
        ruta = carpeta / "version.json"
        if not ruta.is_file():
            raise HTTPException(404, "Todavía no hay versión publicada")
        return json.loads(ruta.read_text(encoding="utf-8"))

    @r.post("/codigo")
    async def pedir_codigo(cuerpo: PedirCodigo, req: Request, despues: BackgroundTasks):
        cel = _celular(cuerpo.celular)
        ficha = next((f for f in await libreta().todas_las_fichas() if normalizar(f.movil) == cel), None)
        ip = req.client.host if req.client else ""
        codigo = accesos.pedir_codigo(cel, ficha.cliente_id if ficha else None, ip)
        if codigo and estado.get("avisos"):
            # n8n lo manda con la plantilla de AUTENTICACIÓN de Meta (botón «copiar código»).
            # Se manda DESPUÉS de responder: si no, la demora delataría quién es cliente.
            despues.add_task(estado["avisos"].enviar, "app_codigo", {"celular": cel, "codigo": codigo})
        # Misma respuesta siempre: no revela quién es cliente.
        return {"ok": True, "mensaje": "Si su número está registrado, le llegará un código por WhatsApp."}

    @r.post("/entrar")
    async def entrar(cuerpo: Entrar, req: Request, despues: BackgroundTasks):
        if not accesos.puede_probar(req.client.host if req.client else ""):
            raise HTTPException(429, "Demasiados intentos. Espere 15 minutos.")
        res = accesos.entrar(_celular(cuerpo.celular), cuerpo.codigo, cuerpo.equipo)
        if not res:
            raise HTTPException(401, "Código incorrecto o vencido. Pida otro.")
        llave, s = res
        try:
            await sesiones().guardar(llave, s)
        except BaseNoDisponible:   # sigue en memoria: entra igual, y si reiniciamos volverá a pedir el código
            pass
        if estado.get("avisos"):
            despues.add_task(estado["avisos"].enviar, "app_entrada", {
                "cliente_id": s.cliente_id, "celular": s.celular, "texto": cuenta.texto_entrada(s.equipo)})
        return {"llave": llave, "vence": s.vence.isoformat(), "cliente_id": s.cliente_id}

    @r.get("/yo")
    async def yo(authorization: str | None = Header(default=None)):
        s, _ = await sesion(authorization)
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
        s, _ = await sesion(authorization)
        f = await libreta().ficha(s.cliente_id)
        if not f:
            raise HTTPException(404)
        return {**asistente.activacion(f), "modelos": modelos()}

    @r.post("/nombre-asistente")
    async def nombre_asistente(cuerpo: NombreAsistente, authorization: str | None = Header(default=None)):
        s, _ = await sesion(authorization)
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
        s, _ = await sesion(authorization)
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
        _, llave = await sesion(authorization)
        try:
            await sesiones().salir(llave)
        except BaseNoDisponible:
            raise HTTPException(503, "No se pudo cerrar la sesión. Intente en un minuto.")
        return {"ok": True}

    @r.post("/salir-de-todo")
    async def salir_de_todo(authorization: str | None = Header(default=None)):
        s, _ = await sesion(authorization)
        try:
            return {"ok": True, "cerradas": await sesiones().cerrar_todas(s.cliente_id)}
        except BaseNoDisponible:
            raise HTTPException(503, "No se pudieron cerrar las sesiones. Intente en un minuto.")

    @r.get("/sesiones")
    async def ver_sesiones(authorization: str | None = Header(default=None)):
        s, llave = await sesion(authorization)
        try:
            todas = await sesiones().listar(s.cliente_id)
        except BaseNoDisponible:
            raise HTTPException(503, "Intente en un minuto.")
        return {"sesiones": [{"id": h[:16], "equipo": x.equipo or "Celular", "vence": x.vence.isoformat(),
                              "esta": h == _huella(llave)} for h, x in todas.items()]}

    @r.post("/sesiones/cerrar")
    async def cerrar_sesion(cuerpo: CerrarSesion, authorization: str | None = Header(default=None)):
        s, _ = await sesion(authorization)
        try:
            if not await sesiones().cerrar_una(s.cliente_id, cuerpo.id):
                raise HTTPException(404, "Esa sesión ya estaba cerrada")
        except BaseNoDisponible:
            raise HTTPException(503, "No se pudo cerrar la sesión. Intente en un minuto.")
        return {"ok": True}

    @r.post("/borrar-cuenta")
    async def borrar_cuenta(despues: BackgroundTasks, authorization: str | None = Header(default=None)):
        """El cliente sale de la SESIÓN, nunca del cuerpo. La app pide confirmar antes de llamar aquí."""
        s, _ = await sesion(authorization)
        try:
            debe = await cuenta.borrar(libreta(), accesos, estado, s.cliente_id)
        except (BaseNoDisponible, OSError):
            raise HTTPException(503, "No se pudo borrar todo ahora. Intente de nuevo en unos minutos.")
        if estado.get("avisos"):
            despues.add_task(estado["avisos"].enviar, "app_cuenta_borrada",
                             {"celular": s.celular, "texto": cuenta.despedida(debe)})
        return {"ok": True}

    return r
