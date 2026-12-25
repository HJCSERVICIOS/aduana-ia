"""Términos y Política de Privacidad: públicos, al día y con la misma versión en todos lados."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main
from app.planes import VERSION_REGLAS
from herramientas import armar_legal

RAIZ = Path(__file__).resolve().parents[2]
ANDROID = RAIZ / "android/app/src/main"


@pytest.mark.parametrize("clave", ["terminos", "privacidad"])
def test_paginas_publicas_sin_token(clave):
    cli = TestClient(main.api)
    for ruta in (f"/{clave}", f"/{clave}.html"):
        r = cli.get(ruta)
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
        assert "📥 Descargar versión en PDF" in r.text and f'href="{clave}.pdf"' in r.text
    r = cli.get(f"/{clave}.pdf")
    assert r.content.startswith(b"%PDF") and r.headers["content-disposition"].startswith("attachment")
    assert cli.get(f"/{clave}.json").status_code == 404


@pytest.mark.parametrize("clave", ["terminos", "privacidad"])
def test_la_pagina_guardada_sale_del_texto_actual(clave):
    """Si falla: python3 -m herramientas.armar_legal"""
    assert (main.LEGAL / f"{clave}.html").read_text("utf-8") == armar_legal.pagina(clave)


def test_misma_version_en_textos_servidor_y_app():
    kt = (ANDROID / "java/pe/aduanaia/app/Legal.kt").read_text("utf-8")
    ios = (RAIZ / "ios/Aduana/Legal.swift").read_text("utf-8")
    assert re.search(r'version = "([^"]+)"', ios)[1] == VERSION_REGLAS
    assert re.search(r'VERSION = "([^"]+)"', kt)[1] == VERSION_REGLAS == armar_legal.datos()["version"]


@pytest.mark.parametrize("pantalla", ["activity_main", "activity_planes"])
def test_la_casilla_no_viene_marcada(pantalla):
    xml = (ANDROID / f"res/layout/{pantalla}.xml").read_text("utf-8")
    assert 'android:checked="false"' in xml.split("@+id/aceptoLegal")[1].split("/>")[0]


def test_el_aviso_de_grabacion_suena_antes_que_los_abuelitos():
    """La cláusula 2 lo promete: primero el aviso, después el «¿aló?» y la grabación."""
    assert "«Llamada grabada y atendida por un sistema automático»" in (main.LEGAL / "terminos.html").read_text("utf-8")
    assert "Esta llamada la está grabando la secretaria automática de la casa" in (
        main.LEGAL / "terminos.html").read_text("utf-8")
    plan = (RAIZ / "servidor/asterisk/extensions.conf").read_text("utf-8")
    entrada = plan.split("[desde-troncal]")[1]
    sonidos = re.findall(r"Playback\(([^)]*)", entrada)
    assert sonidos[:2] == ["aduana/aviso-abuelos", "aduana/aviso-grabacion"]


def test_cada_quien_oye_su_aviso(monkeypatch):
    """Abuelitos grabados: su propia frase. Los demás: la general."""
    async def troleo(_usuario):
        return modo
    monkeypatch.setattr(main.planes, "troleo", troleo)
    monkeypatch.setattr(main.config, "lista_negra", ["999111222"])
    cli = TestClient(main.api, client=("127.0.0.1", 5000))
    for modo, esperado in (("grabado", "abuelos"), ("ia", "general"), ("colgar", "general")):
        assert cli.get("/aviso", params={"numero": "999111222"}).text == esperado
    modo = "grabado"
    assert cli.get("/aviso", params={"numero": "999333444"}).text == "general"
    assert TestClient(main.api, client=("8.8.8.8", 5000)).get("/aviso").status_code == 403


def test_casilla_y_recuadro_de_grabacion():
    casilla = (ANDROID / "res/values/strings.xml").read_text("utf-8")
    assert "serán atendidas, procesadas y grabadas por un sistema automatizado" in casilla
    android = re.search(r'legal_acepto">(.+?)</string>', casilla)[1]
    ios = re.search(r'casilla = "(.+)"', (RAIZ / "ios/Aduana/Legal.swift").read_text("utf-8"))[1]
    assert re.sub(r"\(legal:\w+\)", "", ios) == android
    cuerpo = (main.LEGAL / "privacidad.html").read_text("utf-8").split("<main>")[1]
    assert cuerpo.index('id="grabacion"') < cuerpo.index('id="responsable"')


def test_los_plazos_de_borrado_de_la_politica_son_los_del_servidor():
    env = (RAIZ / "servidor/.env.example").read_text("utf-8")
    texto = (main.LEGAL / "privacidad.html").read_text("utf-8")
    for var in ("GRABACIONES_DIAS", "GRABACIONES_DIAS_EVIDENCIA"):
        assert f"{re.search(rf'^{var}=(\d+)', env, re.M)[1]} días" in texto
