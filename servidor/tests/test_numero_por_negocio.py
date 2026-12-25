"""Dos números (Héctor 25-dic): uno de Aduana y otro de Secretaria VIP en la misma central."""

from fastapi.testclient import TestClient

from app import main
from app.config import config
from secretaria.libreta import LibretaMemoria
from secretaria.modelos import Ficha


def ficha(**kw):
    base = dict(cliente_id="abogado-1", negocio="Estudio Pérez", profesional="el doctor Pérez",
                horario={}, minutos_por_cita=30, plan="vip_59", habilidades={"horario": False})
    return Ficha(**{**base, **kw})


def _cliente(lib, demo=""):
    main.estado["libreta"] = lib
    antes = config.secretaria_demo_cliente
    config.secretaria_demo_cliente = demo
    return antes


def test_el_profesional_llama_al_numero_de_secretaria():
    antes = _cliente(LibretaMemoria([ficha(movil="911000001")]))
    try:
        cli = TestClient(main.api)
        r = cli.get("/portero", params={"numero": "911000001", "hablo": 1, "ms": 900, "negocio": "secretaria"})
        assert r.text == "secretaria/abogado-1"
        # en el número de Secretaria nunca suenan los abuelitos
        assert cli.get("/saludo", params={"numero": "933000003", "negocio": "secretaria"}).text == "silencio"
    finally:
        main.estado["libreta"] = None
        config.secretaria_demo_cliente = antes


def test_quien_no_es_cliente_va_a_la_demo_o_se_cuelga():
    lib = LibretaMemoria([ficha(cliente_id="demo", movil="900000009")])
    antes = _cliente(lib)
    try:
        cli = TestClient(main.api)
        params = {"numero": "933000003", "hablo": 1, "ms": 900, "negocio": "secretaria"}
        assert cli.get("/portero", params=params).text == "colgar"
        config.secretaria_demo_cliente = "demo"
        assert cli.get("/portero", params=params).text == "secretaria/demo"
    finally:
        main.estado["libreta"] = None
        config.secretaria_demo_cliente = antes


def test_emergencias_pasan_aunque_sea_el_numero_de_secretaria():
    antes = _cliente(LibretaMemoria([]))
    try:
        cli = TestClient(main.api)
        r = cli.get("/portero", params={"numero": "105", "hablo": 1, "ms": 900, "negocio": "secretaria"})
        assert r.text == "pasar"
    finally:
        main.estado["libreta"] = None
        config.secretaria_demo_cliente = antes
