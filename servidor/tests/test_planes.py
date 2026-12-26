"""Planes de Aduana: elegir no es pagar, y las troleadas siguen al plan."""

import asyncio
import re
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main
from app.planes import PLANES, AlmacenPlanes, AlmacenPlanesSupabase, PlanInvalido, Planes
from app.portero import LIMA

HOY = datetime(2026, 12, 28, 10, 0, tzinfo=LIMA)
FIN = HOY + timedelta(days=30)


def corre(coro):
    return asyncio.run(coro)


def gastar(p, n, ahora=HOY):
    for _ in range(n):
        corre(p.contar("ana", corre(p.troleo("ana", ahora)), ahora))


def test_tarifario_aprobado():
    assert [(p.clave, p.precio, p.troleadas, p.audios_whatsapp) for p in PLANES.values()] == [
        ("basico", 19.90, 10, 0), ("plus", 29.90, 30, 10), ("full", 39.90, 60, 20)]
    assert [p.clave for p in PLANES.values() if p.elige_numeros] == ["full"]


def test_la_app_muestra_los_mismos_planes():
    kt = (Path(__file__).resolve().parents[2] / "android/app/src/main/java/pe/aduanaia/app/Planes.kt").read_text("utf-8")
    enapp = re.findall(r'Plan\("(\w+)", "([^"]+)", "([\d,]+)", (\d+)', kt)
    assert enapp == [(p.clave, p.nombre, f"{p.precio:.2f}".replace(".", ","), str(p.troleadas))
                     for p in PLANES.values()]


def test_sin_plan_no_hay_troleadas():
    p = Planes()
    assert corre(p.troleo("ana", HOY)) == "colgar"
    assert corre(p.estado("ana", HOY))["plan"] == ""


def test_elegir_un_plan_pagado_no_lo_enciende():
    p = Planes()
    corre(p.elegir("ana", "full", True, HOY))
    e = corre(p.estado("ana", HOY))
    assert (e["plan"], e["pendiente"], e["troleadas_quedan"]) == ("", "full", 0)
    assert corre(p.troleo("ana", HOY)) == "colgar"


def test_hay_que_aceptar_las_reglas():
    p = Planes()
    with pytest.raises(PlanInvalido):
        corre(p.elegir("ana", "basico", False, HOY))
    assert corre(p.almacen.leer("ana")).reglas_aceptadas == ""


def test_no_hay_plan_gratis_y_los_datos_viejos_no_estorban():
    p = Planes()
    with pytest.raises(PlanInvalido):
        corre(p.elegir("ana", "prueba", True, HOY))
    p.almacen.datos["suscripciones"]["ana"] = {
        "usuario_id": "ana", "plan": "prueba", "vence": FIN.isoformat(), "prueba_usada": True}
    assert corre(p.troleo("ana", HOY)) == "colgar"
    assert corre(p.estado("ana", HOY))["plan"] == ""


@pytest.mark.parametrize("clave,tope", [("basico", 10), ("plus", 30), ("full", 60)])
def test_tope_segun_el_plan(clave, tope):
    p = Planes()
    corre(p.activar("ana", clave, FIN, "op-0001", PLANES[clave].precio, HOY))
    gastar(p, tope - 1)
    assert corre(p.troleo("ana", HOY)) == "ia"
    gastar(p, 5)                          # las grabadas de después no descuentan
    assert corre(p.troleo("ana", HOY)) == "grabado"
    assert corre(p.almacen.usos("ana", "2026-12")) == tope
    assert corre(p.troleo("ana", HOY + timedelta(days=5))) == "ia"   # mes nuevo
    assert corre(p.troleo("ana", FIN)) == "colgar"                   # venció


def test_subir_de_plan_conserva_lo_usado_y_el_anterior_sigue_mientras_paga():
    p = Planes()
    corre(p.activar("ana", "basico", FIN, "op-0001", 19.90, HOY))
    gastar(p, 10)
    corre(p.elegir("ana", "plus", True, HOY))
    e = corre(p.estado("ana", HOY))
    assert (e["plan"], e["pendiente"]) == ("basico", "plus")
    corre(p.activar("ana", "plus", FIN, "op-0002", 29.90, HOY))
    e = corre(p.estado("ana", HOY))
    assert (e["plan"], e["pendiente"], e["troleadas_quedan"]) == ("plus", "", 20)


def test_volver_al_plan_actual_quita_el_pendiente():
    p = Planes()
    corre(p.activar("ana", "basico", FIN, "op-0001", 19.90, HOY))
    corre(p.elegir("ana", "full", True, HOY))
    corre(p.elegir("ana", "basico", True, HOY))
    assert corre(p.estado("ana", HOY))["pendiente"] == ""


def test_una_operacion_enciende_un_solo_plan():
    p = Planes()
    corre(p.activar("ana", "basico", FIN, "op-0001", 19.90, HOY))
    corre(p.activar("ana", "full", FIN, "op-0001", 39.90, HOY))      # repetida: no sube de plan
    assert corre(p.estado("ana", HOY))["plan"] == "basico"
    with pytest.raises(PlanInvalido):
        corre(p.activar("beto", "basico", FIN, "op-0001", 19.90, HOY))


def test_sobrevive_al_reinicio(tmp_path):
    ruta = str(tmp_path / "datos" / "planes.json")
    p = Planes(AlmacenPlanes(ruta))
    corre(p.activar("ana", "basico", FIN, "op-0001", 19.90, HOY))
    gastar(p, 3)
    assert corre(Planes(AlmacenPlanes(ruta)).estado("ana", HOY))["troleadas_quedan"] == 7


def test_supabase_caido_no_gasta_ia_ni_tumba_la_llamada():
    a = AlmacenPlanesSupabase("https://x.supabase.co", "k")
    a.cliente = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    p = Planes(a)
    assert corre(p.troleo("ana", HOY)) == "grabado"
    corre(p.contar("ana", "grabado", HOY))


def test_api_la_app_no_puede_activarse_sola(monkeypatch):
    monkeypatch.setattr(main.planes, "almacen", AlmacenPlanes())
    monkeypatch.setattr(main.config, "api_token", "clave-app")
    monkeypatch.setattr(main.config, "planes_token", "")
    monkeypatch.setattr(main.config, "lista_negra", ["999111222"])
    cli = TestClient(main.api)
    app = {"X-Token": "clave-app"}
    assert cli.get("/plan").status_code == 401
    assert cli.post("/plan", json={"plan": "plus"}, headers=app).status_code == 400
    r = cli.post("/plan", json={"plan": "plus", "acepta_reglas": True}, headers=app).json()
    assert (r["plan"], r["pendiente"]) == ("", "plus")

    usuario = main.config.titular_id
    pago = {"usuario_id": usuario, "plan": "plus", "operacion": "GPA.1234", "monto": 29.90,
            "vence": (datetime.now(LIMA) + timedelta(days=30)).isoformat()}
    assert cli.post("/plan/activar", json=pago, headers={"X-Token-Planes": ""}).status_code == 401
    monkeypatch.setattr(main.config, "planes_token", "clave-cobro")
    assert cli.post("/plan/activar", json=pago, headers={**app, "X-Token-Planes": "clave-app"}).status_code == 401
    spam = {"numero": "999111222", "hablo": 1, "ms": 1200}
    assert cli.get("/portero", params=spam).text == "colgar"
    r = cli.post("/plan/activar", json=pago, headers={"X-Token-Planes": "clave-cobro"}).json()
    assert (r["plan"], r["troleadas_quedan"]) == ("plus", 30)
    assert cli.get("/portero", params=spam).text == "ia"


def test_una_troleada_gratis_por_dia_en_la_prueba():
    p = Planes()
    corre(p.activar("ana", "basico", HOY + timedelta(days=37), "op-0001", 39.90, HOY))
    corre(p.regalar("ana", 7, HOY))
    gastar(p, 1)
    e = corre(p.estado("ana", HOY))
    assert (e["troleadas_quedan"], e["regalo_hoy"], bool(e["regalo_hasta"])) == (10, False, True)   # no toca su plan
    gastar(p, 10)
    assert corre(p.troleo("ana", HOY)) == "grabado"
    gastar(p, 1, HOY + timedelta(days=2))            # la de ayer no se acumula
    assert corre(p.troleo("ana", HOY + timedelta(days=2))) == "grabado"
    p2 = Planes()
    corre(p2.activar("ana", "basico", HOY + timedelta(days=37), "op-0001", 39.90, HOY))
    corre(p2.regalar("ana", 7, HOY))
    gratis = [d for d in range(10) if corre(p2.estado("ana", HOY + timedelta(days=d)))["regalo_hoy"]]
    assert gratis == list(range(7))
