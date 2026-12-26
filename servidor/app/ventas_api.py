"""Rutas de venta de Aduana IA. Tres puertas distintas:

- vendedor: su sesión (X-Sesion), que sale de su código y su clave.
- Héctor:   PLANES_TOKEN (X-Token-Planes), la misma clave que confirma pagos.
- cliente:  su celular y su código de activación; después, el token de su app.
"""

from __future__ import annotations

import hmac
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .config import config
from .correlacion import correlador
from .planes import PLANES
from .portero import LIMA
from .ventas import ACTIVACION_ASISTIDA, COMISION_NUEVO, COMISION_RENOVACION, DIAS_PRUEBA, VentaInvalida, por_devolver, ventas

WEB = Path(__file__).resolve().parents[1] / "ventas_web"
SEGURIDAD = {
    "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "microphone=(self)", "Cache-Control": "no-cache",
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                               "img-src 'self' data:; media-src 'self' blob:; frame-ancestors 'none'; "
                               "base-uri 'none'; form-action 'none'",
}


class Entrada(BaseModel):
    codigo: str = Field(max_length=40)
    clave: str = Field(max_length=100)


class NuevaVenta(BaseModel):
    nombre: str = Field(max_length=80)
    celular: str = Field(max_length=20)
    plan: str
    acepta: bool = False


class CodigoYape(BaseModel):
    codigo: str = Field(max_length=3)


class NuevoVendedor(BaseModel):
    codigo: str = Field(max_length=40)
    nombre: str = Field(max_length=80)
    clave: str = Field(default="", max_length=100)
    celular: str = Field(default="", max_length=20)
    activo: bool = True


class PagoVisto(BaseModel):
    operacion: str = Field(max_length=100)
    monto: float


class Devolucion(BaseModel):
    operacion: str = Field(max_length=100)


class Activacion(BaseModel):
    celular: str = Field(max_length=20)
    codigo: str = Field(max_length=20)


def soles(x: float) -> str:
    return f"S/ {x:.2f}".replace(".", ",")


def los_planes() -> list[dict]:
    return [{"clave": p.clave, "nombre": p.nombre, "precio": p.precio, "troleadas": p.troleadas,
             "audios": p.audios_whatsapp, "elige": p.elige_numeros, "recomendado": p.recomendado}
            for p in PLANES.values()]


def videos() -> list[int]:
    """Las demos que ya tienen video (1 vendedor, 2 cliente). Pesan mucho para git: van en `descargas/`."""
    return [n for n in (1, 2) if video(n).is_file()]


def video(n: int) -> Path:
    return Path(config.descargas_dir) / f"aduana-demo-{n}.mp4"


def pagina(nombre: str) -> FileResponse:
    return FileResponse(WEB / nombre, headers=SEGURIDAD)


def crear_router(estado: dict) -> APIRouter:
    r = APIRouter()

    def dueno(token: str | None):
        esperado = config.planes_token
        if not esperado or esperado in (config.api_token, config.app_token) or not token \
                or not hmac.compare_digest(token.encode(), esperado.encode()):
            raise HTTPException(401, "Clave de administrador incorrecta")

    async def avisar(evento: str, celular: str, texto: str):
        if estado.get("avisos"):
            await estado["avisos"].enviar(evento, {"celular": celular, "texto": texto})

    async def mandar_codigo(venta: dict, codigo: str):
        if codigo:
            await avisar("aduana_codigo", venta["celular"],
                         f"Hola, {venta['nombre'].split()[0]}. Recibimos tu pago de {soles(venta['monto'])}. "
                         f"Tu código para activar Aduana IA es {codigo}. Ábrelo en la app, en «Activar con mi código». "
                         f"Es personal: no se lo dictes a nadie.")
        elif venta["estado"] == "activa":
            await avisar("aduana_renovada", venta["celular"],
                         f"Recibimos tu pago de {soles(venta['monto'])}. Tu plan {PLANES[venta['plan']].nombre} "
                         "de Aduana IA suma 30 días más. No tienes que hacer nada.")

    # ---------- páginas ----------
    @r.get("/vendedor")
    async def pagina_vendedor():
        return pagina("vendedor.html")

    @r.get("/demo")
    async def pagina_cliente():
        return pagina("cliente.html")

    @r.get("/demo/datos")
    async def precios():
        """Lo único que la demo del cliente pide a la central: los precios de hoy y si hay video."""
        return {"planes": los_planes(), "asistida": ACTIVACION_ASISTIDA, "videos": videos()}

    @r.get("/panel")
    async def pagina_panel():
        return pagina("panel.html")

    @r.get("/vendedor/video/{n}.mp4")
    async def ver_video(n: int):
        if n not in videos():
            raise HTTPException(404)
        return FileResponse(video(n), media_type="video/mp4", headers=SEGURIDAD)

    @r.get("/vendedor/{archivo:path}")
    async def archivo_vendedor(archivo: str):
        ruta = (WEB / archivo).resolve()
        if not ruta.is_relative_to(WEB) or not ruta.is_file():
            raise HTTPException(404)
        return pagina(archivo)

    # ---------- vendedor ----------
    @r.post("/ventas/entrar")
    async def entrar(e: Entrada):
        return await ventas.entrar(e.codigo, e.clave)

    @r.get("/ventas/mias")
    async def mias(x_sesion: str | None = Header(default=None)):
        v = await ventas.vendedor_de(x_sesion)
        return {"nombre": v["nombre"], "codigo": v["codigo"], "ventas": await ventas.lista(v["codigo"]),
                "planes": los_planes(),
                "asistida": ACTIVACION_ASISTIDA, "comisiones": await ventas.comisiones(v["codigo"]),
                "comision_nuevo": COMISION_NUEVO, "comision_renovacion": COMISION_RENOVACION,
                "yape": {"numero": config.aduana_yape_numero, "titular": config.aduana_yape_titular},
                "app": config.aduana_app_url, "videos": videos()}

    @r.post("/ventas")
    async def registrar(c: NuevaVenta, x_sesion: str | None = Header(default=None)):
        v = await ventas.vendedor_de(x_sesion)
        venta = await ventas.registrar(v["codigo"], c.nombre, c.celular, c.plan, c.acepta)
        return {"id": venta["id"]}

    @r.post("/ventas/{venta_id}/yape")
    async def declarar(venta_id: str, c: CodigoYape, x_sesion: str | None = Header(default=None)):
        v = await ventas.vendedor_de(x_sesion)
        venta, codigo = await ventas.declarar_yape(venta_id, v["codigo"], c.codigo)
        if codigo or venta["estado"] == "activa":
            await mandar_codigo(venta, codigo)
        return {"estado": venta["estado"]}   # el código nunca se le muestra al vendedor

    @r.post("/ventas/{venta_id}/cancelar")
    async def cancelar(venta_id: str, x_sesion: str | None = Header(default=None)):
        v = await ventas.vendedor_de(x_sesion)
        return {"estado": (await ventas.anular(venta_id, v["codigo"]))["estado"]}

    # ---------- Héctor ----------
    @r.get("/ventas/panel")
    async def ver_panel(x_token_planes: str | None = Header(default=None)):
        dueno(x_token_planes)
        return {"ventas": await ventas.lista(),
                "vendedores": [{k: v[k] for k in ("codigo", "nombre", "celular", "activo")}
                               | {"comisiones": await ventas.comisiones(v["codigo"])}
                               for v in await ventas.almacen.buscar("vendedores")]}

    @r.post("/ventas/vendedores")
    async def guardar_vendedor(v: NuevoVendedor, x_token_planes: str | None = Header(default=None)):
        dueno(x_token_planes)
        return await ventas.guardar_vendedor(v.codigo, v.nombre, v.clave, v.celular, v.activo)

    @r.post("/ventas/vendedores/{codigo}/comision")
    async def pagar_comision(codigo: str, p: PagoVisto, x_token_planes: str | None = Header(default=None)):
        dueno(x_token_planes)
        return await ventas.pagar_comision(codigo, p.operacion, p.monto)

    @r.post("/ventas/{venta_id}/pago")
    async def pago(venta_id: str, p: PagoVisto, x_token_planes: str | None = Header(default=None)):
        dueno(x_token_planes)
        venta, codigo = await ventas.confirmar_pago(venta_id, p.operacion, p.monto)
        await mandar_codigo(venta, codigo)
        return {"estado": venta["estado"], "codigo": codigo}

    @r.post("/ventas/{venta_id}/codigo")
    async def otro_codigo(venta_id: str, x_token_planes: str | None = Header(default=None)):
        dueno(x_token_planes)
        venta, codigo = await ventas.codigo_nuevo(venta_id)
        await mandar_codigo(venta, codigo)
        return {"codigo": codigo}

    @r.post("/ventas/{venta_id}/anular")
    async def anular(venta_id: str, x_token_planes: str | None = Header(default=None)):
        dueno(x_token_planes)
        return {"estado": (await ventas.anular(venta_id))["estado"]}

    @r.post("/ventas/{venta_id}/devuelta")
    async def devuelta(venta_id: str, d: Devolucion, x_token_planes: str | None = Header(default=None)):
        dueno(x_token_planes)
        venta = await ventas.devuelta(venta_id, d.operacion)
        await avisar("aduana_devuelto", venta["celular"],
                     f"Te devolvimos {soles(por_devolver(venta))} de tu mes de Aduana IA. Operación {d.operacion.strip()}. "
                     "Gracias por probarla.")
        return {"estado": venta["estado"]}

    # ---------- aviso de Yape del celular de cobro ----------
    @r.post("/ventas/yape/aviso")
    async def aviso_yape(req: Request, x_token: str | None = Header(default=None)):
        """Mismo formato que manda Notification Forwarder a Secretaria; aquí se cruza con ventas de Aduana."""
        if not config.yape_token or not x_token or not hmac.compare_digest(x_token.encode(),
                                                                           config.yape_token.encode()):
            raise HTTPException(401, "Token inválido")
        from secretaria import yape
        from secretaria.api import AvisoYape
        a = AvisoYape(**await req.json())
        titulo, cuerpo, paquete = a.todo()
        ms = a.timestamp_ms or a.postTime
        cuando = datetime.fromtimestamp(ms / 1000, LIMA) if ms else datetime.now(LIMA)
        texto = f"{titulo}. {cuerpo}" if titulo and titulo not in cuerpo else cuerpo
        y = yape.leer_aviso(texto, cuando, yape.id_de_aviso(paquete, titulo, cuerpo, cuando))
        if not y:
            return {"ok": True, "ignorado": True}
        hecho = await ventas.llego_yape(y.id, y.monto, y.codigo, y.nombre, cuando)
        if hecho:
            await mandar_codigo(*hecho)
        return {"ok": True, "confirmada": bool(hecho)}

    # ---------- app del cliente ----------
    @r.post("/activar")
    async def activar(a: Activacion):
        c = await ventas.activar(a.celular, a.codigo)
        correlador.telefonos[c["celular"]] = c["usuario_id"]
        cuenta = await ventas.cuenta_de(c["token"])
        return {"token": c["token"], "numero_aduana": config.numero_aduana, "plan": await ver(cuenta)}

    async def ver(cuenta: dict) -> dict:
        return await ventas.planes.estado(cuenta["usuario_id"]) | await ventas.resumen(cuenta)

    @r.post("/plan/desafiliar")
    async def desafiliar(x_token: str | None = Header(default=None)):
        cuenta = await ventas.cuenta_de(x_token or "")
        if not cuenta:
            raise HTTPException(401, "Token inválido")
        e = await ver(await ventas.desafiliar(cuenta))
        if e["devolucion"]:
            await avisar("aduana_devolucion", cuenta["celular"],
                         f"Listo, te desafiliaste de Aduana IA dentro de tus {DIAS_PRUEBA} días. "
                         f"Te vamos a devolver {soles(e['devolucion'])} de tu mes; la activación asistida no se devuelve. No te olvides de quitar los desvíos en la app.")
        return e

    r.ver_cliente = ver
    return r


def al_fallar(_req: Request, e: VentaInvalida):
    from fastapi.responses import JSONResponse
    return JSONResponse({"detail": str(e)}, status_code=e.codigo)
