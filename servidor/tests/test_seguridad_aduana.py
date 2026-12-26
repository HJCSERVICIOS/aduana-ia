"""Ataques contra Aduana: tener un plan sin pagarlo, usar la clave del celular de más y leer grabaciones."""

import asyncio
import os
import time
from datetime import datetime, timedelta

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app import llamada, main
from app.almacen import AlmacenSupabase
from app.planes import PLANES, AlmacenPlanes, PlanInvalido, Planes
from app.portero import LIMA
from comun import grabaciones

HOY = datetime(2026, 12, 28, 10, 0, tzinfo=LIMA)
FIN = HOY + timedelta(days=30)
APP, MAESTRA, COBRO = "a" * 32, "m" * 32, "c" * 32


def corre(coro):
    return asyncio.run(coro)


def plan(p, quien="ana", ahora=HOY):
    return corre(p.estado(quien, ahora))["plan"]


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(main.planes, "almacen", AlmacenPlanes())
    for k, v in {"api_token": MAESTRA, "app_token": APP, "planes_token": COBRO}.items():
        monkeypatch.setattr(main.config, k, v)
    return TestClient(main.api)


def pago(**cambios):
    return {"usuario_id": main.config.titular_id, "plan": "full", "operacion": "GPA.1234", "monto": 39.90,
            "vence": (datetime.now(LIMA) + timedelta(days=30)).isoformat(), **cambios}


# ---------- plan sin pagar ----------

@pytest.mark.parametrize("monto", [0, -5, 1, 19.90, 39.88, float("nan")])
def test_pagar_menos_no_enciende_el_plan(monto):
    p = Planes()
    with pytest.raises(PlanInvalido):
        corre(p.activar("ana", "full", FIN, "OP-0001", monto, HOY))
    assert plan(p) == ""


def test_un_pago_no_regala_anos():
    p = Planes()
    with pytest.raises(PlanInvalido):
        corre(p.activar("ana", "full", HOY + timedelta(days=3650), "OP-0001", 39.90, HOY))
    corre(p.activar("ana", "full", FIN, "OP-0001", 39.90, HOY))
    corre(p.activar("ana", "full", FIN + timedelta(days=31), "OP-0002", 39.90, HOY))   # renovar antes: sí
    assert plan(p, ahora=FIN + timedelta(days=30)) == "full"


class _Lento(AlmacenPlanes):
    """Cede el turno en cada lectura, como una base de datos real."""
    async def leer(self, usuario_id):
        s = await super().leer(usuario_id)
        await asyncio.sleep(0)
        return s


def test_el_mismo_pago_a_la_vez_para_varios_enciende_uno_solo():
    p = Planes(_Lento())

    async def ataque():
        return await asyncio.gather(*[p.activar(f"u{i}", "full", FIN, op, 39.90, HOY) for i, op in
                                      enumerate(["OP-0001", "op-0001", " OP-0001 ", "Op-0001"])],
                                    return_exceptions=True)
    r = corre(ataque())
    assert sum(isinstance(x, PlanInvalido) for x in r) == 3
    assert [plan(p, f"u{i}") for i in range(4)].count("full") == 1


def test_devolucion_apaga_el_plan_y_ese_pago_no_vuelve_a_servir():
    p = Planes()
    corre(p.activar("ana", "full", FIN, "OP-0001", 39.90, HOY))
    assert corre(p.anular("op-0001", HOY)) == "ana"
    assert plan(p) == "" and corre(p.troleo("ana", HOY)) == "colgar"
    with pytest.raises(PlanInvalido):
        corre(p.activar("ana", "full", FIN, "OP-0001", 39.90, HOY))
    corre(p.anular("OP-0001", HOY))                 # repetir la anulación no rompe nada
    with pytest.raises(PlanInvalido):
        corre(p.anular("OP-9999", HOY))


def test_devolver_la_subida_vuelve_al_plan_que_si_pago():
    p = Planes()
    corre(p.activar("ana", "basico", FIN, "OP-0001", 19.90, HOY))
    corre(p.activar("ana", "full", FIN, "OP-0002", 39.90, HOY))
    corre(p.anular("OP-0002", HOY))
    assert plan(p) == "basico"
    corre(p.activar("ana", "plus", FIN, "OP-0003", 29.90, HOY))
    corre(p.anular("OP-0001", HOY))                 # un pago viejo no apaga el vigente
    assert plan(p) == "plus"


def test_elegir_plan_a_la_vez_que_se_anula_no_revive_el_plan():
    p = Planes(_Lento())
    corre(p.activar("ana", "full", FIN, "OP-0001", 39.90, HOY))

    async def ataque():
        await asyncio.gather(p.elegir("ana", "plus", True, HOY), p.anular("OP-0001", HOY))
    corre(ataque())
    assert plan(p) == ""


def test_llamadas_a_la_vez_no_pasan_del_tope():
    p = Planes(_Lento())
    corre(p.activar("ana", "basico", FIN, "OP-0001", 19.90, HOY))

    async def rafaga():
        return await asyncio.gather(*[p.tomar("ana", HOY) for _ in range(25)])
    r = corre(rafaga())
    assert (r.count("ia"), r.count("grabado")) == (PLANES["basico"].troleadas, 15)


# ---------- claves ----------

def test_la_clave_del_celular_solo_sirve_para_lo_suyo(api):
    app = {"X-Token": APP}
    assert api.get("/plan", headers=app).status_code == 200
    assert api.get("/ajustes", headers=app).status_code == 200
    assert api.post("/rechazo", json={"numero": "999111222"}, headers=app).status_code == 200
    for ruta, cuerpo in (("/decision/x", {"decision": "si", "celular": "987000001"}),
                         ("/secretaria/pagos", {"cliente_id": "dr-1", "plan": "vip_59", "monto": 59.9})):
        assert api.post(ruta, json=cuerpo, headers=app).status_code == 401
    for clave in (APP, MAESTRA, "", "ñ"):
        h = {"X-Token": APP, "X-Token-Planes": clave.encode()}
        assert api.post("/plan/activar", json=pago(), headers=h).status_code == 401
        assert api.post("/plan/anular", json={"operacion": "GPA.1234"}, headers=h).status_code == 401
    assert api.get("/plan", headers=app).json()["plan"] == ""


def test_si_la_clave_de_cobro_repite_la_del_celular_no_activa(api, monkeypatch):
    monkeypatch.setattr(main.config, "planes_token", APP)
    assert api.post("/plan/activar", json=pago(), headers={"X-Token-Planes": APP}).status_code == 401
    assert any("iguales" in m for m in main.config.revisar_claves())


def test_la_app_no_puede_colar_campos_de_pago(api):
    r = api.post("/plan", headers={"X-Token": APP}, json={
        "plan": "full", "acepta_reglas": True, "vence": "2099-01-01T00:00:00-05:00", "pendiente": "", "monto": 39.9})
    assert (r.json()["plan"], r.json()["pendiente"]) == ("", "full")


def test_api_activar_y_anular(api):
    h = {"X-Token-Planes": COBRO}
    assert api.post("/plan/activar", json=pago(monto=1), headers=h).status_code == 400
    sin_monto = {k: v for k, v in pago().items() if k != "monto"}
    assert api.post("/plan/activar", json=sin_monto, headers=h).status_code == 422
    assert api.post("/plan/activar", json=pago(), headers=h).json()["plan"] == "full"
    assert api.post("/plan/anular", json={"operacion": "GPA.1234"}, headers=h).json()["plan"] == ""
    assert api.post("/plan/activar", json=pago(), headers=h).status_code == 400


# ---------- grabaciones ----------

@pytest.fixture
def clave(monkeypatch):
    k = Fernet.generate_key().decode()
    monkeypatch.setenv("GRABACIONES_CLAVE", k)
    return k


def test_la_grabacion_llega_cifrada_al_disco(clave, tmp_path, monkeypatch):
    ruta = tmp_path / "g" / "x.wav.cif"
    assert llamada._guardar_wav(str(ruta), b"\x01\x02" * 800, 16000, 1)
    assert b"RIFF" not in ruta.read_bytes() and ruta.stat().st_mode & 0o077 == 0
    assert grabaciones.abrir(ruta)[:4] == b"RIFF"
    monkeypatch.setenv("GRABACIONES_CLAVE", f"{Fernet.generate_key().decode()},{clave}")   # clave rotada
    assert grabaciones.abrir(ruta)[:4] == b"RIFF"
    monkeypatch.setenv("GRABACIONES_CLAVE", Fernet.generate_key().decode())
    with pytest.raises(ValueError):
        grabaciones.abrir(ruta)


@pytest.mark.parametrize("mala", ["", "corta"])
def test_sin_clave_no_se_guarda_nada(mala, tmp_path, monkeypatch):
    monkeypatch.setenv("GRABACIONES_CLAVE", mala)
    assert not llamada._guardar_wav(str(tmp_path / "x.wav.cif"), b"\x01\x02", 16000, 1)
    assert not list(tmp_path.iterdir())


def test_se_borran_solas_y_las_viejas_sin_cifrar_se_cifran(clave, tmp_path):
    viejo = time.time() - 31 * 86400
    (tmp_path / "vieja.wav").write_bytes(b"RIFF")
    os.utime(tmp_path / "vieja.wav", (viejo, viejo))
    (tmp_path / "nueva.wav").write_bytes(b"RIFF")
    assert grabaciones.cifrar_sueltas(tmp_path) == 2
    assert grabaciones.borrar_viejas(tmp_path, 30) == 1
    assert [x.name for x in tmp_path.iterdir()] == ["nueva.wav.cif"]


def test_borrado_en_supabase_respeta_la_evidencia():
    pedidos, filas = [], {"not.is.true": [{"id": 1, "grabacion": "grabaciones/a.wav.cif"}, {"id": 2, "grabacion": None}],
                          "is.true": []}

    def responder(req):
        pedidos.append(req)
        if req.method == "GET":
            tipo = req.url.params["infraccion_horario"]
            return httpx.Response(200, json=filas.pop(tipo, []))
        return httpx.Response(200, json=[])
    a = AlmacenSupabase("https://x.supabase.co", "k")
    a.cliente = httpx.AsyncClient(transport=httpx.MockTransport(responder))
    assert corre(a.borrar_viejas(30, 365)) == 2
    borrar = next(r for r in pedidos if r.method == "DELETE")
    assert borrar.read() == b'{"prefixes":["a.wav.cif"]}'
    assert next(r for r in pedidos if r.method == "PATCH").url.params["id"] == "in.(1,2)"
    plazos = {r.url.params["infraccion_horario"]: r.url.params["creado"] for r in pedidos if r.method == "GET"}
    assert plazos["is.true"] < plazos["not.is.true"]     # la evidencia dura más
