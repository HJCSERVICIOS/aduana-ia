"""Demo 1 (lo que dice el vendedor) y Demo 2 (el cliente ve la app funcionando), Héctor 25-dic."""

import asyncio
import json
from datetime import date, datetime

import pytest

from secretaria import cambios, comisiones, explicada
from secretaria.emergencia import es_emergencia
from secretaria.libreta import LIMA
from secretaria.modelos import INSCRIPCION, PLANES, Ficha
from secretaria.ordenes_simples import interpretar
from secretaria.profesiones import PERFILES
from test_activacion import m  # noqa: F401

DEMOS = {"vendedor": explicada.del_vendedor(), "suscriptor": explicada.del_suscriptor(numero="01 640 9000")}
OTRA = {"nombre": "maría suárez", "profesion": "Abogada"}


def todo(demo):
    return json.dumps(demo, ensure_ascii=False)


def test_la_demo_1_pide_la_clave_del_vendedor(m):  # noqa: F811
    assert m.c.get("/vender/explicada").status_code == 401
    assert m.c.post("/vender/explicada/cliente", json=OTRA).status_code == 401
    assert m.c.get("/vender/explicada", headers=m.h).json() == json.loads(todo(DEMOS["vendedor"]))


def test_la_demo_2_sale_con_el_nombre_y_el_rubro_del_cliente_y_no_guarda_nada(m):  # noqa: F811
    t = todo(m.c.post("/vender/explicada/cliente", json=OTRA, headers=m.h).json())
    assert "Hola, María Suárez" in t and "de la doctora María Suárez" in t and "su sentencia sale el jueves" in t
    assert "Carlos Concha" not in t and "paciente" not in t
    assert not asyncio.run(m.lib.todas_las_fichas())
    assert m.c.post("/vender/explicada/cliente", json={"nombre": "maría"}, headers=m.h).status_code == 400


@pytest.mark.parametrize("rubro", [*PERFILES])
def test_la_demo_2_se_arma_para_todas_las_profesiones(rubro):
    f = Ficha(cliente_id="d", negocio="Ana Ríos", nombre="Ana Ríos", profesional="Ana Ríos", rubro=rubro)
    assert "None" not in todo(explicada.del_suscriptor(f))


def test_la_demo_2_se_abre_sin_clave_y_no_habla_de_comisiones(m):  # noqa: F811
    r = m.c.get("/app/demo")
    assert r.status_code == 200 and "comisi" not in r.text.lower()
    assert "<!--VISOR-->" not in r.text + m.c.get("/vender").text and "/*DEMO*/null" not in r.text


def test_la_demo_1_lleva_desde_abrir_hasta_cobrar():
    partes = list(dict.fromkeys(e["parte"] for e in DEMOS["vendedor"]["escenas"]))
    assert partes == ["Prepárese", "Abra la conversación", "Sus argumentos", "Muéstrela", "Responda sus dudas",
                      "Cierre la venta", "Sus comisiones"]


@pytest.mark.parametrize("quien", DEMOS)
def test_los_montos_son_los_que_se_cobran_y_la_activacion_no_se_devuelve(quien):
    texto = " ".join(e["di"] for e in DEMOS[quien]["escenas"])     # se dice en voz alta, no solo se dibuja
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
    assert tabla[1] == ("Le yapean S/ 40", "15 de enero")
    assert comisiones.dia_de_pago(venta.pagar_desde) == date(2027, 1, 15) and tabla[3] == ("Le yapean S/ 5", "28 de febrero")


def test_lo_que_ensena_a_escribir_se_entiende():
    ahora = datetime(2026, 12, 26, 9, 0, tzinfo=LIMA)
    dichos = [x[1] for e in DEMOS["suscriptor"]["escenas"] if e["ve"]["tipo"] == "celular" for x in e["ve"]["datos"][1:] if x[0] == "yo"]
    assert dichos == ["Sí", "Si llama Rosa Díaz, dile que sus resultados ya están listos",
                      "Estoy de vacaciones hasta el 5 de enero", "configurar"]
    [recado] = interpretar(dichos[1], ahora)
    assert (recado.tipo, recado.nombre, recado.texto) == ("recado", "Rosa Díaz", "sus resultados ya están listos")
    assert es_emergencia("su papá tuvo un accidente")
    f = Ficha(cliente_id="d", negocio="x", profesional="Ana")
    assert "Que descanse" in cambios.responder(f, dichos[2], ahora.date())
    assert f.vacaciones_hasta == "2027-01-05"
