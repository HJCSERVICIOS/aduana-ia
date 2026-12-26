"""El aplicativo del VENDEDOR: /vender (Héctor 25-dic). Es otro que el del cliente: se instala desde el navegador.

Entra con su código y su clave, le muestra la demo al cliente con SU nombre y profesión y, si le gusta, lo
registra, le enseña el QR de Yape y sube la captura. El código de activación le llega al cliente solo,
cuando el pago se confirma (activacion.py): el vendedor no lo ve ni puede activar a nadie.

- GET  /vender                              la página (demo, registro y sus clientes)
- POST /vender/entrar                       código + clave → llave de 12 horas
- GET  /vender/yo                           su nombre y los planes con su precio
- GET  /vender/explicada                    Demo 1: lo que dice para vender y cómo cobra (explicada.py)
- POST /vender/explicada/cliente            Demo 2: el cliente ve la app funcionando con su nombre; no guarda nada
- GET  /vender/clientes                     cómo va cada cliente suyo (nunca llamadas ni recados)
- POST /vender/clientes                     registra y pide el pago
- POST /vender/clientes/{id}/cobro          otra vez el QR, o con otro plan
- GET  /vender/clientes/{id}/tarjeta.png    la tarjeta de Yape de ese cliente
- POST /vender/clientes/{id}/captura        la captura del Yapeo (cuerpo = imagen)
- POST /vender/clientes/{id}/codigo         manda otro código al WhatsApp del cliente
- POST /vender/demo                        demostración en vivo con el nombre del cliente (demo_viva.py)
- POST /vender/demo/{id}/llamar | decir | colgar | paciente | chat   hablarle o escribirle a esa secretaria
- GET  /vender/demo/{id}                    lo nuevo de su WhatsApp (también si llamó de verdad)
- GET  /vender/demo/{id}/{llamar|whatsapp}.png   QR para llamarla o escribirle desde el celular del cliente
- GET  /vender/manifest.json, icono.png     para instalarla como aplicativo del vendedor
- POST /vender/salir

La llave va en la cabecera X-Llave (Authorization la usa la clave del simulador).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import io
import re
import secrets
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from app.almacen import normalizar
from app.config import config

from . import activacion, cobro, comisiones, explicada, legal
from .acceso_app import Accesos
from .config_simulada import leer_profesion_libre
from .demo_viva import DURA, MAX_TURNOS, Demo, demos
from .libreta import LIMA
from .modelos import INSCRIPCION, PLANES, Ficha
from .tratamiento import armar_profesional, de_quien

PAGINA = Path(__file__).with_name("vender.html")
DURA_SESION = timedelta(hours=12)      # una jornada: si pierde el celular, mañana ya no sirve
MAX_IMAGEN = 5 * 1024 * 1024
CABECERAS = {"Cache-Control": "no-store", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
             "Permissions-Policy": "microphone=(self)",
             "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; style-src 'unsafe-inline'; "
                                        "script-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"}


# ---------------- la clave ----------------

def _derivar(clave: str, sal: bytes) -> bytes:
    return hashlib.scrypt(clave.encode(), salt=sal, n=2**14, r=8, p=1, dklen=32)


def poner_clave(v) -> str:
    """Clave nueva al azar (8 letras y números). Se devuelve una sola vez; en la ficha queda su huella."""
    clave = "".join(secrets.choice(activacion.LETRAS) for _ in range(8))
    sal = secrets.token_bytes(16)
    v.clave_huella = f"{sal.hex()}${_derivar(clave, sal).hex()}"
    return clave


def clave_correcta(v, clave: str) -> bool:
    # Sin vendedor se calcula igual, para que la demora no delate qué códigos existen.
    sal, _, huella = (v.clave_huella if v and v.clave_huella else "00" * 16 + "$").partition("$")
    limpia = re.sub(r"[\s-]", "", clave or "").upper()[:64]
    return hmac.compare_digest(_derivar(limpia, bytes.fromhex(sal)).hex(), huella)


# ---------------- rutas ----------------

class Entrada(BaseModel):
    codigo: str = Field(max_length=40)
    clave: str = Field(max_length=64)


class NuevoCliente(BaseModel):
    nombre: str = Field(max_length=80)
    profesion: str = Field(default="", max_length=60)
    celular: str = Field(max_length=20)
    dni: str = Field(max_length=12)
    plan: str
    acepto: bool = False     # la casilla que marca el CLIENTE; llega sin marcar


class ElegirPlan(BaseModel):
    plan: str


class NuevaDemo(BaseModel):
    nombre: str = Field(max_length=80)
    profesion: str = Field(default="", max_length=60)
    celular: str = Field(default="", max_length=20)


class Dicho(BaseModel):
    texto: str = Field(max_length=500)


def leer_cliente(nombre: str, profesion: str) -> tuple[str, str, str, str]:
    """(nombre, rubro, género, profesión como la dijo). El género sale de la profesión o del nombre."""
    from .llamada_simulada import senor_o_senora
    nombre = " ".join(w[:1].upper() + w[1:] for w in nombre.split())
    if len(nombre.split()) < 2 or not re.fullmatch(r"[^\W\d_][^\d_<>]*", nombre):
        raise HTTPException(400, "Escriba nombre y apellido")
    rubro, genero, dicha = leer_profesion_libre(profesion) or ("otro", "", "")
    return nombre, rubro, genero or ("f" if senor_o_senora(nombre) == "señora" else "m"), dicha


def leer_celular(texto: str) -> str:
    cel = normalizar(texto)
    if not re.fullmatch(r"9\d{8}", cel):
        raise HTTPException(400, "El celular tiene 9 números y empieza en 9")
    return cel


def planes_a_la_venta() -> list[dict]:
    """El principal va primero: es el que nombra el guion y el que se muestra en la demo."""
    planes = [{"id": k, "nombre": cobro.nombre_plan(k), "precio": p["precio"], "minutos": p["minutos"],
               "primer_pago": round(p["precio"] + INSCRIPCION, 2)}
              for k, p in PLANES.items() if not p.get("prueba")]
    return sorted(planes, key=lambda x: not PLANES[x["id"]].get("principal"))


def crear_router(estado: dict) -> APIRouter:
    """Va DESPUÉS de api.crear_router: usa sus funciones de registrar, pedir el pago y leer la captura."""
    r = APIRouter(prefix="/vender")
    accesos = estado.setdefault("accesos_vendedor", Accesos())
    candado = estado.setdefault("candado_pagos", asyncio.Lock())

    def libreta():
        if estado.get("libreta") is None:
            raise HTTPException(503, "Secretaria apagada")
        return estado["libreta"]

    async def vendedor(llave: str | None):
        s = accesos.sesion(llave)
        v = await libreta().vendedor(s.cliente_id) if s else None
        if not v or not v.activo:
            raise HTTPException(401, "Vuelva a entrar con su código y su clave")
        return v

    async def cliente_suyo(llave: str | None, cliente_id: str) -> Ficha:
        v = await vendedor(llave)
        f = await libreta().ficha(cliente_id)
        if not f or f.vendedor != v.codigo:      # el de otro vendedor es como si no existiera
            raise HTTPException(404, "Ese cliente no está en su lista")
        return f

    def plan_valido(plan: str) -> str:
        if plan not in {p["id"] for p in planes_a_la_venta()}:
            raise HTTPException(400, "Elija un plan de la lista")
        return plan

    async def pedir_pago(f: Ficha, plan: str) -> dict:
        if not activacion.por_pagar(f):
            raise HTTPException(409, "Ese cliente ya está activo")
        if f.por_activar:
            raise HTTPException(409, "Ese cliente ya pagó: falta que ponga su código de activación")
        await estado["pedir"](f, plan_valido(plan))
        return resumen(f, cobro.precio(f, plan))

    def resumen(f: Ficha, por_cobrar: float = 0.0) -> dict:
        e = activacion.estado(f, datetime.now(LIMA))
        if e["fase"] == "desafiliado" and por_cobrar:      # vuelve: ya se le pidió su nuevo pago
            e = {**e, "fase": "por_pagar", "texto": "Vuelve: falta su pago."}
        return {"id": f.cliente_id, "nombre": cobro.trato_tarjeta(f), "celular": f.movil, "fase": e["fase"],
                "texto": e["texto"], "por_cobrar": por_cobrar if e["fase"] == "por_pagar" else 0.0,
                "inscripcion": INSCRIPCION if cobro.debe_inscripcion(f) else 0.0}

    @r.get("", response_class=HTMLResponse)
    async def pagina():
        return HTMLResponse(PAGINA.read_text(encoding="utf-8").replace("<!--VISOR-->", explicada.visor()), headers=CABECERAS)

    @r.post("/entrar")
    async def entrar(c: Entrada, req: Request):
        codigo = re.sub(r"[^A-Za-z0-9-]", "", c.codigo).upper()
        if not accesos.puede_intentar(codigo, req.client.host if req.client else ""):
            raise HTTPException(429, "Demasiados intentos. Espere 15 minutos.")
        v = await libreta().vendedor(codigo) if codigo else None
        if not await asyncio.to_thread(clave_correcta, v, c.clave) or not v.activo:
            raise HTTPException(401, "Código o clave incorrectos")
        llave, _ = accesos.abrir(v.codigo, v.celular, dura=DURA_SESION)
        return {"llave": llave, "nombre": v.nombre}

    @r.post("/salir")
    async def salir(x_llave: str | None = Header(default=None)):
        accesos.salir(x_llave or "")
        return {"ok": True}

    @r.get("/yo")
    async def yo(x_llave: str | None = Header(default=None)):
        v = await vendedor(x_llave)
        return {"nombre": v.nombre, "codigo": v.codigo, "planes": planes_a_la_venta(), "inscripcion": INSCRIPCION,
                "gana_venta": comisiones.BONO_ALTA, "gana_renovacion": comisiones.RESIDUAL,
                "dias": activacion.DIAS_GARANTIA, "demo_real": bool(estado.get("demo_real"))}

    @r.get("/explicada")
    async def aprender(x_llave: str | None = Header(default=None)):
        await vendedor(x_llave)
        return explicada.del_vendedor()

    @r.post("/explicada/cliente")
    async def que_la_vea(c: NuevaDemo, x_llave: str | None = Header(default=None)):
        from . import vendedor_whatsapp as vw
        v = await vendedor(x_llave)
        nombre, rubro, genero, _ = leer_cliente(c.nombre, c.profesion)
        trato = vw.ficha_de_alta(vw.Alta(nombre, rubro, genero, "", ""), v.codigo)["tratamiento"]
        f = Ficha(cliente_id="demo", negocio=nombre, nombre=nombre, rubro=rubro, genero=genero, tratamiento=trato,
                  profesional=armar_profesional(trato, nombre, genero), nombre_asistente="Laura")
        return explicada.del_suscriptor(f, config.secretaria_numero or "")

    @r.get("/clientes")
    async def clientes(x_llave: str | None = Header(default=None)):
        v = await vendedor(x_llave)
        salida = []
        for f in await libreta().todas_las_fichas():
            if f.vendedor == v.codigo:
                pedido = await libreta().cobro_reciente(f.cliente_id) if activacion.por_pagar(f) else None
                se_fue = (f.desafiliacion or {}).get("fecha", "")
                if pedido and se_fue and pedido.creado <= datetime.fromisoformat(se_fue):
                    pedido = None        # lo que se le pidió antes de desafiliarse ya no cuenta
                salida.append(resumen(f, pedido.monto if pedido else 0.0))
        return salida

    @r.post("/clientes")
    async def registrar(c: NuevoCliente, x_llave: str | None = Header(default=None)):
        from . import vendedor_whatsapp as vw
        v = await vendedor(x_llave)
        if not c.acepto:
            raise HTTPException(400, legal.FALTA_ACEPTAR)
        plan_valido(c.plan)
        nombre, rubro, genero, dicha = leer_cliente(c.nombre, c.profesion)
        cel = leer_celular(c.celular)
        if await libreta().ficha("cli-" + cel):
            raise HTTPException(409, "Ese celular ya está registrado. Búsquelo en «Mis clientes».")
        datos = vw.ficha_de_alta(vw.Alta(nombre, rubro, genero, cel, c.dni), v.codigo)
        f = await estado["registrar"]({**datos, "profesion": dicha}, f"casilla en la página del vendedor {v.codigo}")
        return await pedir_pago(f, c.plan)

    @r.post("/clientes/{cliente_id}/cobro")
    async def cobrar(cliente_id: str, c: ElegirPlan, x_llave: str | None = Header(default=None)):
        return await pedir_pago(await cliente_suyo(x_llave, cliente_id), c.plan)

    @r.get("/clientes/{cliente_id}/tarjeta.png")
    async def tarjeta(cliente_id: str, x_llave: str | None = Header(default=None)):
        f = await cliente_suyo(x_llave, cliente_id)
        pedido = await libreta().cobro_reciente(cliente_id)
        if not pedido:
            raise HTTPException(404, "Primero elija el plan")
        try:
            return Response(cobro.tarjeta_png(f, pedido), media_type="image/png", headers=CABECERAS)
        except FileNotFoundError:
            raise HTTPException(503, "Falta configurar el QR de Yape de la empresa")

    @r.post("/clientes/{cliente_id}/captura")
    async def captura(cliente_id: str, req: Request, x_llave: str | None = Header(default=None)):
        """No activa nada por sí sola: tiene que calzar con el aviso real que Yape le manda a la empresa."""
        f = await cliente_suyo(x_llave, cliente_id)
        tipo = (req.headers.get("content-type") or "").split(";")[0].strip()
        if tipo not in ("image/jpeg", "image/png", "image/webp"):
            raise HTTPException(415, "Suba la captura como imagen")
        imagen = await req.body()
        if not imagen or len(imagen) > MAX_IMAGEN:
            raise HTTPException(413, "Imagen vacía o muy grande")
        if not activacion.por_pagar(f) or f.por_activar:
            raise HTTPException(409, "Ese pago ya está confirmado")
        if not accesos.puede_intentar("captura:" + f.cliente_id):
            raise HTTPException(429, "Demasiadas capturas. Espere 15 minutos.")
        res = await estado["captura"](imagen, tipo, f.movil)
        return {**resumen(await libreta().ficha(cliente_id)), "respuesta": res["respuesta"]}

    @r.post("/clientes/{cliente_id}/codigo")
    async def otro_codigo(cliente_id: str, x_llave: str | None = Header(default=None)):
        f = await cliente_suyo(x_llave, cliente_id)
        if not accesos.puede_intentar("codigo:" + f.cliente_id):
            raise HTTPException(429, "Ya se mandaron varios. Espere 15 minutos.")
        async with candado:
            try:
                await activacion.enviar_codigo(libreta(), estado["avisos"], f)
            except ValueError as e:
                raise HTTPException(409, str(e))
        return {"ok": True, "texto": f"Le mandé un código nuevo a su WhatsApp ({f.movil}). El anterior ya no sirve."}

    # ---------- la demostración en vivo ----------
    async def la_demo(llave: str | None, demo_id: str) -> Demo:
        v = await vendedor(llave)
        d = demos.de_vendedor(demo_id, v.codigo)
        if not d:
            raise HTTPException(410, "Esa demostración ya terminó. Empiece otra.")
        return d

    def gastar_turno(d: Demo):
        d.turnos += 1
        if d.turnos > MAX_TURNOS:
            raise HTTPException(429, "Esta demostración ya fue larga. Empiece otra.")

    def como_va(d: Demo, dicho: list[dict] | None = None) -> dict:
        return {"dicho": dicho or [], "terminada": bool(d.llamada and d.llamada.terminada), "chat": d.chat, "paciente": d.paciente,
                "llamo_de_verdad": d.llamadas_reales > 0}

    @r.post("/demo")
    async def empezar_demo(c: NuevaDemo, x_llave: str | None = Header(default=None)):
        from . import vendedor_whatsapp as vw
        v = await vendedor(x_llave)
        nombre, rubro, genero, _ = leer_cliente(c.nombre, c.profesion)
        real = bool(estado.get("demo_real"))
        cel = leer_celular(c.celular) if c.celular.strip() else ""
        if cel and await libreta().ficha("cli-" + cel):
            raise HTTPException(409, "Ese celular ya está registrado en Secretaria VIP")
        datos = vw.ficha_de_alta(vw.Alta(nombre, rubro, genero, cel, ""), v.codigo)
        try:
            d = demos.crear(v.codigo, nombre=nombre, rubro=rubro, tratamiento=datos["tratamiento"], genero=genero,
                            celular=cel)
        except ValueError as e:
            raise HTTPException(429, str(e))
        return {"id": d.id, "cliente": cobro.trato_tarjeta(d.ficha),
                "rubro": rubro, "titulo": "Secretaria " + de_quien(d.ficha.profesional), "minutos": int(DURA.total_seconds() // 60),
                "numero": config.secretaria_numero if real and cel else "",
                "whatsapp": config.secretaria_whatsapp if real and cel else ""}

    @r.get("/demo/{demo_id}")
    async def ver_demo(demo_id: str, x_llave: str | None = Header(default=None)):
        return como_va(await la_demo(x_llave, demo_id))

    @r.post("/demo/{demo_id}/llamar")
    async def demo_llamar(demo_id: str, x_llave: str | None = Header(default=None)):
        d = await la_demo(x_llave, demo_id)
        gastar_turno(d)
        await d.colgar()
        return como_va(d, (await d.llamar()).dialogo)

    @r.post("/demo/{demo_id}/decir")
    async def demo_decir(demo_id: str, c: Dicho, x_llave: str | None = Header(default=None)):
        d = await la_demo(x_llave, demo_id)
        gastar_turno(d)
        if not c.texto.strip():
            raise HTTPException(400, "No escuché nada")
        try:
            return como_va(d, await d.decir(c.texto.strip()))
        except ValueError as e:
            raise HTTPException(409, str(e))

    @r.post("/demo/{demo_id}/colgar")
    async def demo_colgar(demo_id: str, x_llave: str | None = Header(default=None)):
        d = await la_demo(x_llave, demo_id)
        await d.colgar()
        return como_va(d)

    @r.post("/demo/{demo_id}/chat")
    async def demo_chat(demo_id: str, c: Dicho, x_llave: str | None = Header(default=None)):
        d = await la_demo(x_llave, demo_id)
        gastar_turno(d)
        if c.texto.strip():
            await d.escribir(c.texto.strip())
        return como_va(d)

    @r.post("/demo/{demo_id}/paciente")
    async def demo_paciente(demo_id: str, c: Dicho, x_llave: str | None = Header(default=None)):
        d = await la_demo(x_llave, demo_id)
        gastar_turno(d)
        if c.texto.strip():
            await d.paciente_escribe(c.texto.strip())
        return como_va(d)

    @r.get("/demo/{demo_id}/{que}.png")
    async def demo_qr(demo_id: str, que: str, x_llave: str | None = Header(default=None)):
        await la_demo(x_llave, demo_id)
        from .bienvenida import numero_marcable
        destino = {"llamar": config.secretaria_numero and "tel:" + numero_marcable(config.secretaria_numero),
                   "whatsapp": config.secretaria_whatsapp
                   and f"https://wa.me/51{normalizar(config.secretaria_whatsapp)}?text=Hola"}.get(que)
        if not destino or not estado.get("demo_real"):
            raise HTTPException(404)
        return Response(qr_png(destino), media_type="image/png", headers=CABECERAS)

    # ---------- para instalarla en el celular del vendedor ----------
    @r.get("/manifest.json")
    async def manifiesto():
        return JSONResponse({"name": "Secretaria VIP · Ventas", "short_name": "Ventas VIP", "start_url": "/vender",
                             "scope": "/vender", "display": "standalone", "lang": "es-PE",
                             "background_color": "#4a145a", "theme_color": "#4a145a",
                             "icons": [{"src": "/vender/icono.png", "sizes": "512x512", "type": "image/png"}]},
                            media_type="application/manifest+json")

    @r.get("/icono.png")
    async def icono():
        return Response(icono_png(), media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})

    @r.get("/secretaria.png")
    async def cara():
        return FileResponse(PAGINA.with_name("marca") / "avatar.png", headers={"Cache-Control": "public, max-age=86400"})

    return r


def qr_png(texto: str) -> bytes:
    import qrcode
    b = io.BytesIO()
    qrcode.make(texto, border=2).save(b, "PNG")
    return b.getvalue()


@lru_cache(maxsize=1)
def icono_png() -> bytes:
    """El icono del vendedor: la misma cara, con franja turquesa de «VENTAS» para no confundirla con la del cliente."""
    from PIL import Image, ImageDraw
    from .tarjeta_yape import MORADO_OSCURO, TURQUESA, _fuente
    lado = 512
    im = Image.new("RGB", (lado, lado), MORADO_OSCURO)
    cara = Image.open(PAGINA.with_name("marca") / "avatar.png").convert("RGBA").resize((380, 380))
    im.paste(cara, (66, 20), cara)
    d = ImageDraw.Draw(im)
    d.rectangle((0, 390, lado, lado), fill=TURQUESA)
    d.text((lado // 2, 450), "VENTAS", font=_fuente(78), fill=MORADO_OSCURO, anchor="mm")
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()
