import asyncio
import json

from secretaria import configuracion
from secretaria.libreta import LibretaMemoria
from secretaria.modelos import Ficha


def test_config_dura_hasta_30_min():
    assert configuracion.MAX_SEGUNDOS >= 1800
    conf = open("asterisk/extensions.conf", encoding="utf-8").read()
    assert "S(1820)" in conf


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
