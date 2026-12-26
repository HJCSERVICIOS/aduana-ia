"""Las dos demos que explican Secretaria VIP: la del vendedor y la del suscriptor (Héctor 25-dic)."""

import json
from datetime import datetime

import pytest

from secretaria import cambios, comisiones, explicada
from secretaria.emergencia import es_emergencia
from secretaria.libreta import LIMA
from secretaria.modelos import INSCRIPCION, PLANES, Ficha
from secretaria.ordenes_simples import interpretar
from test_activacion import m  # noqa: F401

DEMOS = {"vendedor": explicada.del_vendedor(), "suscriptor": explicada.del_suscriptor("01 640 9000")}


def test_la_del_vendedor_pide_su_clave_y_la_del_suscriptor_no(m):  # noqa: F811
    assert m.c.get("/vender/explicada").status_code == 401
    assert m.c.get("/vender/explicada", headers=m.h).json() == json.loads(json.dumps(DEMOS["vendedor"]))
    r = m.c.get("/app/demo")
    assert r.status_code == 200 and "Así funciona su Secretaria VIP" in r.text
    assert "<!--VISOR-->" not in r.text + m.c.get("/vender").text and "/*DEMO*/null" not in r.text


def test_al_suscriptor_no_se_le_habla_de_comisiones(m):  # noqa: F811
    assert "comisi" not in m.c.get("/app/demo").text.lower()


def test_la_del_vendedor_explica_todo_lo_que_pidio_hector():
    partes = list(dict.fromkeys(e["parte"] for e in DEMOS["vendedor"]["escenas"]))
    assert partes == ["Cómo funciona", "Qué hace", "Beneficios", "Cómo venderla", "Cuánto cuesta", "Registrar y cobrar",
                      "Sus comisiones"]


@pytest.mark.parametrize("quien", DEMOS)
def test_los_montos_son_los_que_se_cobran_y_la_activacion_no_se_devuelve(quien):
    texto = " ".join(e["di"] for e in DEMOS[quien]["escenas"])
    p = PLANES["vip_79"]
    for monto in (p["precio"], p["precio"] + INSCRIPCION, INSCRIPCION):
        assert explicada._s(monto) in texto
    assert "activación asistida" in texto and "no se devuelve" in texto and f"{p['minutos']} minutos" in texto


def test_las_fechas_de_cobro_del_ejemplo_son_las_del_programa():
    """El vendedor ve en la demo el mismo día en que de verdad se le paga."""
    f = Ficha(cliente_id="d", negocio="x", profesional="Ana", vendedor="MDP01")
    tabla = next(e for e in DEMOS["vendedor"]["escenas"] if e["titulo"] == "Cuándo cobra")["ve"]["datos"]
    dia = datetime.combine(explicada.EJEMPLO, datetime.min.time(), LIMA)
    [venta] = comisiones.calcular(f, "vip_79", 129.90, INSCRIPCION, dia)
    assert tabla[1] == ("Le tocan S/ 40 desde el", explicada._dia(venta.pagar_desde))


def test_lo_que_ensena_a_escribir_se_entiende():
    ahora = datetime(2026, 12, 26, 9, 0, tzinfo=LIMA)
    [recado] = interpretar(explicada.RECADO[0][1], ahora)
    assert (recado.tipo, recado.nombre, recado.texto) == ("recado", "Juan García", "sus resultados ya están listos")
    [llamar] = interpretar(explicada.RECORDAR[0][1], ahora)
    assert (llamar.tipo, llamar.fecha, llamar.hora) == ("llamar", "2026-12-27", "10:00")
    assert es_emergencia("mi papá tuvo un accidente")
    f = Ficha(cliente_id="d", negocio="x", profesional="Ana")
    assert "Que descanse" in cambios.responder(f, "Estoy de vacaciones hasta el 5 de enero", ahora.date())
    assert f.vacaciones_hasta == "2027-01-05"
