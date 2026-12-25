import asyncio
import json

from secretaria import configuracion
from secretaria.libreta import LibretaMemoria
from secretaria.modelos import Ficha


def test_config_dura_hasta_30_min():
    assert configuracion.MAX_SEGUNDOS == 1200
    conf = open("asterisk/extensions.conf", encoding="utf-8").read()
    assert "S(1220)" in conf


def test_retomar_configuracion():
    f = Ficha("h", "", "", nombre="Héctor")
    assert configuracion.retomar(f) == ""
    f.avance_config = ["asistente", "nombre"]
    t = configuracion.instrucciones_configuracion(f)
    assert "RETOMAR" in t and "Seguimos con la" in t


def test_fichas_se_guardan_en_archivo(tmp_path):
    semilla = tmp_path / "semilla.json"
    semilla.write_text(json.dumps([{"cliente_id": "h", "negocio": "", "profesional": ""}]))
    guardado = tmp_path / "guardado.json"
    lib = LibretaMemoria.desde_json(str(semilla), str(guardado))
    f = asyncio.run(lib.ficha("h"))
    f.nombre, f.avance_config = "Héctor", ["nombre"]
    asyncio.run(lib.guardar_ficha(f))
    otra = LibretaMemoria.desde_json(str(semilla), str(guardado))
    g = asyncio.run(otra.ficha("h"))
    assert g.nombre == "Héctor" and g.avance_config == ["nombre"]


def test_cierre_y_pagos_modo_20_dic():
    from secretaria import configuracion as c
    from secretaria.modelos import Ficha
    f = Ficha(cliente_id="x", negocio="", profesional="el doctor Luis Ramos", rubro="medico")
    assert "control total" in c.cierre(f) and "confidencialidad" in c.cierre(f)
    assert c.responder(f, "pagos_modo", "de a pocos, por favor") and f.modo_recordatorios == "pocos"
    assert "SIEMPRE pregunta" in c.instrucciones_configuracion(f)
