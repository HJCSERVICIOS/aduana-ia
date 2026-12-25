"""Bromas a contactos: sin aceptar la responsabilidad no se trolea a ninguno."""

import asyncio
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import bromas, llamada, main
from app.almacen import AlmacenMemoria, Reputacion
from app.avisos import Avisos
from app.config import Config
from app.planes import AlmacenPlanes, Suscripcion
from app.portero import LIMA, mes_actual
from app.puntaje import Accion

RAIZ = Path(__file__).resolve().parents[2]
ESPOSA = "999111222"
T = {"x-token": "clave"}
ACEPTA = {"numero": "+51 999 111 222", "acepto": True, "version": bromas.VERSION_TEXTO}


def con_plan(plan):
    vence = (datetime.now(LIMA) + timedelta(days=30)).isoformat()
    asyncio.run(main.planes.almacen.guardar(Suscripcion(main.config.titular_id, plan=plan, vence=vence)))


@pytest.fixture
def cli(monkeypatch):
    monkeypatch.setattr(main.config, "api_token", "clave")
    monkeypatch.setattr(main.config, "lista_negra", [])
    monkeypatch.setattr(main.config, "lista_blanca", [])
    monkeypatch.setitem(main.estado, "almacen", AlmacenMemoria())
    monkeypatch.setitem(main.estado, "libreta", None)
    nuevos = bromas.ContactosLlamando()
    monkeypatch.setattr(main, "contactos_llamando", nuevos)
    monkeypatch.setattr(bromas, "contactos_llamando", nuevos)
    monkeypatch.setattr(main.planes, "almacen", AlmacenPlanes())
    con_plan("full")
    return TestClient(main.api)


def permitida(numero=ESPOSA, usuario=None):
    return asyncio.run(bromas.broma_permitida(main.estado["almacen"], usuario or main.config.titular_id, numero))


def sesion(categoria="venta", negra=()):
    """Llamada de ESPOSA evaluada como `categoria`; devuelve (sesión, resultado)."""
    s = llamada.SesionLlamada(Config(lista_negra=list(negra)), main.estado["almacen"], Avisos(""), ESPOSA,
                              Reputacion(reportes_spam=5))

    class Params:
        arguments = {"categoria": categoria, "confianza": 1, "motivo": "hola", "pide_dni": categoria == "venta"}

        async def result_callback(self, r):
            pass

    async def correr():
        await s.mirar_contacto(main.config.titular_id)
        await s.h_evaluar(Params())
        for t in list(s._tareas):
            t.cancel()

    asyncio.run(correr())
    return s, s.resultado


def test_aceptar_guarda_texto_version_y_fecha(cli):
    assert not permitida()
    assert cli.post("/bromas/aceptar", json=ACEPTA, headers=T).status_code == 200
    assert permitida()
    fila = main.estado["almacen"].bromas[0]
    assert (fila["numero"], fila["version"], fila["texto"]) == (ESPOSA, bromas.VERSION_TEXTO, bromas.TEXTO_ACEPTACION)
    assert fila["aceptado"] and fila["retirado"] is None
    # Vale solo para esa persona y para ese suscriptor.
    assert not permitida("988777666")
    assert not permitida(usuario="otro")


@pytest.mark.parametrize("cambio, codigo", [
    ({"acepto": False}, 400), ({"acepto": "true"}, 422), ({"acepto": None}, 422),
    ({"version": "vieja"}, 409), ({"numero": ""}, 400), ({"numero": "105"}, 400), ({"numero": "9" * 40}, 400),
])
def test_sin_aceptacion_valida_no_hay_broma(cli, cambio, codigo):
    assert cli.post("/bromas/aceptar", json=ACEPTA | cambio, headers=T).status_code == codigo
    assert main.estado["almacen"].bromas == []


def test_rutas_piden_token(cli):
    for ruta, cuerpo in (("/bromas/aceptar", ACEPTA), ("/bromas/quitar", {"numero": ESPOSA}), ("/contacto", {"numero": ESPOSA})):
        assert cli.post(ruta, json=cuerpo).status_code == 401


def test_quitar_corta_la_broma_y_deja_la_prueba(cli):
    cli.post("/bromas/aceptar", json=ACEPTA, headers=T)
    assert cli.post("/bromas/quitar", json={"numero": ESPOSA}, headers=T).status_code == 200
    assert not permitida()
    assert main.estado["almacen"].bromas[0]["retirado"] is not None


def test_si_el_texto_cambia_hay_que_aceptar_de_nuevo(cli, monkeypatch):
    cli.post("/bromas/aceptar", json=ACEPTA, headers=T)
    monkeypatch.setattr(bromas, "VERSION_TEXTO", "2027-01-01")
    assert not permitida()


def test_si_no_se_puede_comprobar_no_hay_broma():
    class Caida:
        async def broma_aceptada(self, *a):
            raise OSError("sin base de datos")

    assert not asyncio.run(bromas.broma_permitida(Caida(), "titular-1", ESPOSA))


def test_si_no_se_guarda_la_aceptacion_la_app_se_entera(cli, monkeypatch):
    async def falla(*a):
        raise OSError("sin base de datos")

    monkeypatch.setattr(main.estado["almacen"], "aceptar_broma", falla)
    assert cli.post("/bromas/aceptar", json=ACEPTA, headers=T).status_code == 503


def test_portero_no_trolea_a_un_contacto_ni_con_reportes_ni_lista_negra(cli, monkeypatch):
    main.estado["almacen"].reportes[ESPOSA] = 9
    monkeypatch.setattr(main.config, "lista_negra", [ESPOSA])
    for _ in range(60):   # se acabaron las en vivo del mes: quedan los grabados
        asyncio.run(main.planes.almacen.sumar(main.config.titular_id, mes_actual()))
    pide = {"numero": ESPOSA, "hablo": 1, "ms": 1200}
    assert cli.get("/portero", params=pide).text == "grabado"      # sin saber que es contacto
    cli.post("/contacto", json={"numero": ESPOSA}, headers=T)
    assert cli.get("/portero", params=pide).text == "ia"           # recepción, no abuelitos
    cli.post("/bromas/aceptar", json=ACEPTA, headers=T)
    assert cli.get("/portero", params=pide).text == "grabado"      # aceptó: sí hay broma


def test_la_ia_no_trolea_a_un_contacto_sin_aceptacion(cli):
    assert sesion(negra=[ESPOSA])[1].accion == Accion.PIRATA       # desconocido molesto: igual que siempre
    cli.post("/contacto", json={"numero": ESPOSA}, headers=T)
    for categoria in ("venta", "cobranza", "estafa"):
        s, r = sesion(categoria, negra=[ESPOSA])
        assert r.accion not in (Accion.PIRATA, Accion.ESCUDO, Accion.COLGAR), categoria
        assert s.contacto_sin_broma


def test_con_aceptacion_la_ia_hace_la_broma_y_no_ensucia_el_numero(cli):
    cli.post("/contacto", json={"numero": ESPOSA}, headers=T)
    cli.post("/bromas/aceptar", json=ACEPTA, headers=T)
    s, r = sesion("personal")
    assert r.accion == Accion.PIRATA and s.broma
    # "broma" no suma reportes de spam ni va a Radio Chacota (solo "pirata" va).
    assert s._accion_final() == "broma"


def test_el_aviso_de_contacto_vence():
    ahora = [0.0]
    c = bromas.ContactosLlamando(reloj=lambda: ahora[0])
    c.avisar("u", "+51999111222")
    assert c.es_contacto("u", ESPOSA) and not c.es_contacto("otro", ESPOSA)
    ahora[0] = bromas.VENTANA_CONTACTO_S + 1
    assert not c.es_contacto("u", ESPOSA)


def test_con_secretaria_la_broma_solo_si_tambien_tiene_aduana():
    from app.portero import Decision
    from secretaria.modelos import Ficha
    from secretaria.ruteo import rutear

    d = Decision("ia", "broma", broma=True)
    base = {"cliente_id": "c", "negocio": "Estudio Ana", "profesional": "Ana"}
    assert rutear(d, Ficha(**base, productos=["secretaria", "aduana"]), None, ESPOSA) is d
    assert rutear(d, Ficha(**base, productos=["secretaria"]), None, ESPOSA).accion == "secretaria"


def test_la_app_muestra_el_mismo_texto_que_guarda_el_servidor():
    xml = ET.parse(RAIZ / "android/app/src/main/res/values/strings.xml").getroot()
    textos = {s.get("name"): s.text for s in xml.iter("string")}
    assert textos["broma_texto"] == bromas.TEXTO_ACEPTACION
    assert textos["broma_version"] == bromas.VERSION_TEXTO


def test_elegir_a_quien_trolear_es_del_plan_full(cli):
    con_plan("plus")
    assert cli.post("/bromas/aceptar", json=ACEPTA, headers=T).status_code == 403
    con_plan("full")
    assert cli.post("/bromas/aceptar", json=ACEPTA, headers=T).status_code == 200
    con_plan("plus")      # bajó de plan: sigue siendo un contacto y no se le trolea
    s, r = sesion(negra=[ESPOSA])
    assert not s.broma and s.contacto_sin_broma and r.accion != Accion.PIRATA


def test_la_clave_de_la_app_sirve_y_la_central_publica_las_rutas(cli, monkeypatch):
    monkeypatch.setattr(main.config, "app_token", "clave-app")
    assert cli.post("/contacto", json={"numero": ESPOSA}, headers={"x-token": "clave-app"}).status_code == 200
    publicas = (RAIZ / "servidor/Caddyfile").read_text(encoding="utf-8")
    assert all(r in publicas for r in ("/contacto", "/bromas/aceptar", "/bromas/quitar"))
