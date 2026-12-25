"""Ataques para obtener el plan VIP sin pagar (los 4 vectores de Burp Suite), simulados contra la API.

1. Mass assignment: mandar "plan": "vip_99" (o fechas de pago) al dar de alta.
2/3. Cambiar respuestas / ver datos de más: el plan y los minutos los decide SIEMPRE el servidor.
4. Race condition: el mismo pago mandado 6 veces en paralelo.
"""

import asyncio

import httpx
import pytest
from fastapi import FastAPI, HTTPException

from secretaria import minutos
from secretaria.api import crear_router
from secretaria.libreta import LibretaMemoria

H = {"x-token": "x"}
BASE = {"acepto_terminos": True, "cliente_id": "dr-1", "negocio": "Consultorio Ríos", "nombre": "Ana Ríos", "tratamiento": "doctora",
        "rubro": "medico", "dni": "40123456", "movil": "987111222"}


def _autorizar(t):
    if t != "x":
        raise HTTPException(401)


class _Avisos:
    def __init__(self):
        self.eventos = []

    async def enviar(self, evento, datos):
        self.eventos.append((evento, datos))


@pytest.fixture
def api():
    lib, av = LibretaMemoria([]), _Avisos()
    app = FastAPI()
    app.include_router(crear_router({"libreta": lib, "avisos": av}, _autorizar, lambda: None))
    return app, lib, av


def _correr(coro):
    return asyncio.run(coro)


async def _cliente(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


def test_alta_no_acepta_plan_pagado_ni_campos_del_servidor(api):
    app, lib, _ = api

    async def prueba():
        async with await _cliente(app) as c:
            r = await c.post("/secretaria/fichas", json={**BASE, "plan": "vip_99"}, headers=H)
            assert r.status_code == 403                                  # el VIP solo llega con un pago
            r = await c.post("/secretaria/fichas", headers=H, json={"acepto_terminos": True, 
                **BASE, "pagado_hasta": "2099-12-31", "prueba_desde": "2099-01-01", "referido_por": "yo"})
            assert r.status_code == 200
            f = await lib.ficha("dr-1")
            assert f.plan == "prueba" and f.pagado_hasta == "" and not f.prueba_desde.startswith("2099") \
                and f.referido_por == ""                                 # campos inyectados: ignorados
            # Volver a dar de alta la misma ficha (para reiniciar la prueba o cambiar el plan): no.
            r = await c.post("/secretaria/fichas", json=BASE, headers=H)
            assert r.status_code == 409
    _correr(prueba())


def test_pago_con_monto_menor_no_activa(api):
    app, lib, _ = api

    async def prueba():
        async with await _cliente(app) as c:
            await c.post("/secretaria/fichas", json=BASE, headers=H)
            r = await c.post("/secretaria/pagos", json={"cliente_id": "dr-1", "plan": "vip_99", "monto": 1},
                             headers=H)
            assert r.status_code == 400 and (await lib.ficha("dr-1")).plan == "prueba"
    _correr(prueba())


def test_mismo_pago_en_paralelo_se_aplica_una_sola_vez(api):
    app, lib, av = api

    async def prueba():
        async with await _cliente(app) as c:
            await c.post("/secretaria/fichas", json=BASE, headers=H)
            pago = {"cliente_id": "dr-1", "plan": "vip_59", "monto": 109.90, "operacion": "OP-777"}
            rs = await asyncio.gather(*[c.post("/secretaria/pagos", json=pago, headers=H) for _ in range(6)])
            assert sorted(r.status_code for r in rs) == [200, 409, 409, 409, 409, 409]
            assert len(lib.pagos) == 1
            assert [e for e, _ in av.eventos].count("secretaria_pago_recibido") == 1
    _correr(prueba())


def test_recarga_exige_operacion_y_suma_una_sola_vez(api):
    app, lib, _ = api

    async def prueba():
        async with await _cliente(app) as c:
            await c.post("/secretaria/fichas", json=BASE, headers=H)
            r = await c.post("/secretaria/recargas", json={"cliente_id": "dr-1", "paquete": "60"}, headers=H)
            assert r.status_code == 400                                   # sin n.º de operación, nada
            rc = {"cliente_id": "dr-1", "paquete": "60", "operacion": "OP-9"}
            rs = await asyncio.gather(*[c.post("/secretaria/recargas", json=rc, headers=H) for _ in range(6)])
            assert sorted(r.status_code for r in rs) == [200] + [409] * 5
            s = await minutos.saldo(lib, await lib.ficha("dr-1"))
            assert s.plan_s == (15 + 60) * 60
    _correr(prueba())


def test_clave_del_celular_de_cobro_solo_sirve_para_avisos_de_yape(api, monkeypatch):
    from app.config import config
    monkeypatch.setattr(config, "yape_token", "solo-yape")
    app, _, _ = api

    async def prueba():
        async with await _cliente(app) as c:
            aviso = {"text": "Juan Guevara te envió un pago por S/ 59.90", "package": "com.bcp.innovacxion.yapeapp"}
            r = await c.post("/secretaria/yape/aviso", json=aviso, headers={"Authorization": "Bearer solo-yape"})
            assert r.status_code == 200
            r = await c.post("/secretaria/pagos", json={"cliente_id": "dr-1", "plan": "vip_59", "monto": 59.9},
                             headers={"x-token": "solo-yape"})
            assert r.status_code == 401
    _correr(prueba())
