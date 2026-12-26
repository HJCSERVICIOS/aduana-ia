"""Activar y desafiliar desde la app del cliente (Héctor 25-dic). Las reglas están en activacion.py.

- POST /app/activar      código que le llegó al WhatsApp al pagar: activa su plan y abre la sesión
- POST /app/desafiliar   (con llave) apaga su secretaria; dentro de los 7 días se le devuelve su mes, no la activación asistida
"""

from __future__ import annotations

import asyncio
from datetime import datetime

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field

from app.almacen import normalizar

from . import activacion, legal
from .acceso_app import BuscadorDeSesiones
from .api_app import Entrar, _celular
from .libreta import LIMA, BaseNoDisponible


class Desafiliar(BaseModel):
    motivo: str = Field(default="", max_length=300)
    confirmo: bool = False


def crear_router(estado: dict) -> APIRouter:
    """Va DESPUÉS de api_app.crear_router: comparte sus sesiones (estado["accesos"])."""
    r = APIRouter(prefix="/app")
    accesos = estado["accesos"]
    candado = estado.setdefault("candado_pagos", asyncio.Lock())   # el mismo de los pagos (api.py)

    def listos():
        if estado.get("libreta") is None or estado.get("avisos") is None:
            raise HTTPException(503, "Secretaria apagada")
        return estado["libreta"], estado["avisos"]

    @r.post("/activar")
    async def activar(cuerpo: Entrar, req: Request):
        lib, avisos = listos()
        if not cuerpo.acepto:
            raise HTTPException(400, "Marque que leyó y acepta los Términos y Condiciones y la Política de Privacidad.")
        cel = _celular(cuerpo.celular)
        if not accesos.puede_intentar(cel, req.client.host if req.client else ""):
            raise HTTPException(429, "Demasiados intentos. Espere 15 minutos.")
        async with candado:         # dos toques seguidos no la activan dos veces
            ficha = next((f for f in await lib.todas_las_fichas() if normalizar(f.movil) == cel), None)
            if not ficha or not await activacion.activar(lib, avisos, ficha, cuerpo.codigo, datetime.now(LIMA)):
                raise HTTPException(401, "Ese código no corresponde a ese celular o ya se usó.")
            legal.aceptar(ficha, "app", datetime.now(LIMA))
            await lib.guardar_ficha(ficha)
        llave, s = accesos.abrir(ficha.cliente_id, cel, cuerpo.equipo)
        try:
            await BuscadorDeSesiones(accesos, lib).guardar(llave, s)
        except BaseNoDisponible:
            pass    # ya quedó activa: esta sesión solo durará hasta el próximo reinicio
        return {"llave": llave, "vence": s.vence.isoformat(), "cliente_id": s.cliente_id,
                "estado": activacion.estado(ficha, datetime.now(LIMA))}

    @r.post("/desafiliar")
    async def desafiliar(cuerpo: Desafiliar, authorization: str | None = Header(default=None)):
        # El cliente sale de la SESIÓN, nunca del cuerpo.
        lib, avisos = listos()
        try:
            s = await BuscadorDeSesiones(accesos, lib).buscar((authorization or "").removeprefix("Bearer ").strip())
        except BaseNoDisponible:
            raise HTTPException(503, "Intente en un minuto.")
        if not s:
            raise HTTPException(401, "Vuelva a entrar con su celular")
        if not cuerpo.confirmo:
            raise HTTPException(400, "Falta confirmar")
        async with candado:
            f = await lib.ficha(s.cliente_id)
            if not f:
                raise HTTPException(404)
            return await activacion.desafiliar(lib, avisos, f, datetime.now(LIMA), cuerpo.motivo)

    return r
