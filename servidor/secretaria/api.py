"""Rutas HTTP de la Secretaria VIP (se suman a la API de Aduana, mismo puerto 8080).

- /secretaria/whatsapp : n8n reenvía aquí lo que el profesional escribe por WhatsApp.
- /secretaria/recados  : la app o un panel crean, listan y borran recados.
- /secretaria/fichas   : alta y cambios de la ficha del cliente (lo usa el vendedor).
- /secretaria/movil    : solo Asterisk (local), para transferir al profesional.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from . import minutos
from .libreta import mismo_nombre
from .modelos import PLANES, Ficha, Recado
from .whatsapp import interpretar

MAX_TEXTO = 500


class NuevoRecado(BaseModel):
    cliente_id: str
    para_nombre: str
    texto: str
    para_numero: str = ""
    clave: str = ""
    vence: datetime | None = None

class Mensaje(BaseModel):
    cliente_id: str
    texto: str


def crear_router(estado: dict, autorizar, solo_local) -> APIRouter:
    """estado["libreta"] la pone main.py al arrancar."""
    r = APIRouter(prefix="/secretaria")

    def libreta():
        if estado.get("libreta") is None:
            raise HTTPException(503, "Secretaria apagada")
        return estado["libreta"]

    async def ficha_o_404(cliente_id: str) -> Ficha:
        f = await libreta().ficha(cliente_id)
        if not f:
            raise HTTPException(404, "Cliente sin ficha de Secretaria")
        return f

    @r.post("/recados")
    async def crear(c: NuevoRecado, x_token: str | None = Header(default=None)):
        autorizar(x_token)
        await ficha_o_404(c.cliente_id)
        if len(c.texto) > MAX_TEXTO:
            raise HTTPException(400, f"Recado de máximo {MAX_TEXTO} letras")
        rec = await libreta().crear_recado(Recado(id="", **c.model_dump()))
        return {"ok": True, "id": rec.id}

    @r.get("/recados")
    async def listar(cliente_id: str, x_token: str | None = Header(default=None)):
        autorizar(x_token)
        return [asdict(x) for x in await libreta().recados(cliente_id)]

    @r.delete("/recados/{recado_id}")
    async def borrar(recado_id: str, cliente_id: str, x_token: str | None = Header(default=None)):
        autorizar(x_token)
        if not await libreta().borrar_recado(cliente_id, recado_id):
            raise HTTPException(404, "No existe")
        return {"ok": True}

    @r.post("/fichas")
    async def guardar_ficha(f: dict, x_token: str | None = Header(default=None)):
        autorizar(x_token)
        try:
            ficha = Ficha(**{k: v for k, v in f.items() if k in Ficha.__dataclass_fields__})
        except TypeError as e:
            raise HTTPException(400, f"Ficha incompleta: {e}")
        if ficha.plan not in PLANES:
            raise HTTPException(400, f"Plan desconocido. Opciones: {list(PLANES)}")
        await libreta().guardar_ficha(ficha)
        return {"ok": True}

    @r.get("/minutos")
    async def ver_minutos(cliente_id: str, x_token: str | None = Header(default=None)):
        autorizar(x_token)
        s = await minutos.saldo(libreta(), await ficha_o_404(cliente_id))
        return {"usados_min": s.usados_s // 60, "plan_min": s.plan_s // 60, "quedan_min": s.queda_s // 60}

    @r.post("/whatsapp")
    async def whatsapp(m: Mensaje, x_token: str | None = Header(default=None)):
        """Devuelve el texto que n8n contesta al profesional por WhatsApp."""
        autorizar(x_token)
        lib = libreta()
        ficha = await ficha_o_404(m.cliente_id)
        o = interpretar(m.texto[:MAX_TEXTO + 100])
        if o.tipo == "recado":
            rec = await lib.crear_recado(Recado(id="", cliente_id=ficha.cliente_id, **o.datos))
            extra = " Solo se lo daré si llama de ese número." if rec.para_numero else (
                " Si llama de otro número le pediré la clave." if rec.clave else
                " ⚠️ Sin número ni clave no podré dárselo (por privacidad). Escribe: recado Carmen 987654321: ...")
            return {"respuesta": f"✅ Anotado. Cuando llame {rec.para_nombre} le diré: «{rec.texto}».{extra}"}
        if o.tipo == "aviso":
            ficha.aviso_del_dia = o.datos["texto"]
            await lib.guardar_ficha(ficha)
            return {"respuesta": f"✅ Aviso para todos hoy: «{ficha.aviso_del_dia}»"}
        if o.tipo == "aviso_borrar":
            ficha.aviso_del_dia = ""
            await lib.guardar_ficha(ficha)
            return {"respuesta": "✅ Aviso borrado"}
        if o.tipo == "listar":
            pend = await lib.recados(ficha.cliente_id)
            if not pend:
                return {"respuesta": "No tienes recados pendientes."}
            return {"respuesta": "Recados pendientes:\n" + "\n".join(f"• {x.para_nombre}: {x.texto}" for x in pend)}
        if o.tipo == "borrar":
            borrados = [x for x in await lib.recados(ficha.cliente_id) if mismo_nombre(x.para_nombre, o.datos["para_nombre"])]
            for x in borrados:
                await lib.borrar_recado(ficha.cliente_id, x.id)
            return {"respuesta": f"🗑️ Borré {len(borrados)} recado(s)."}
        if o.tipo == "minutos":
            s = await minutos.saldo(lib, ficha)
            return {"respuesta": f"Te quedan {s.queda_s // 60} de {s.plan_s // 60} minutos este mes."}
        return {"respuesta": "No entendí. Ejemplos:\n• recado Carmen: su sentencia sale el martes\n"
                             "• aviso: hoy estoy en audiencia hasta las 3\n• recados\n• minutos"}

    @r.get("/movil", response_class=PlainTextResponse)
    async def movil(req: Request, cliente: str):
        """Para el dialplan: celular del profesional al que se transfiere."""
        solo_local(req)
        f = await libreta().ficha(cliente)
        return f.movil if f and f.transferir != "nadie" else ""

    return r
