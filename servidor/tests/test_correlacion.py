"""Plan B: saber de qué suscriptor es una llamada desviada a un número compartido."""

import asyncio

from app.correlacion import Correlador, numero_de_cabecera


class Reloj:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def nuevo(**tel):
    reloj = Reloj()
    return Correlador(telefonos=tel, reloj=reloj), reloj


def test_cabecera_diversion_manda():
    c, _ = nuevo(**{"977725034": "hector"})
    r = c.resolver_ya("999111222", diversion="<sip:+51977725034@proveedor.pe>;reason=user-busy")
    assert (r.usuario_id, r.metodo) == ("hector", "cabecera")


def test_history_info_primera_entrada():
    assert numero_de_cabecera("<sip:977725034@x;cause=486>;index=1,<sip:014567890@y>;index=1.1") == "977725034"
    assert numero_de_cabecera("") == ""


def test_plan_b_cruza_numero_y_hora():
    c, reloj = nuevo()
    c.registrar_rechazo("ana", "+51 999 111 222")
    reloj.t += 3
    r = c.resolver_ya("sip:+51999111222@troncal")
    assert (r.usuario_id, r.metodo) == ("ana", "plan_b")
    # El aviso se consume: no sirve para otra llamada.
    assert c.resolver_ya("999111222").metodo == "sin_dato"


def test_aviso_vencido_no_sirve():
    c, reloj = nuevo()
    c.registrar_rechazo("ana", "999111222")
    reloj.t += 25
    assert c.resolver_ya("999111222").usuario_id is None


def test_el_mismo_numero_a_dos_clientes_no_se_adivina():
    """El desvío de Ana puede demorar más que el de Beto: elegir «el más cercano» le daría su llamada a Beto."""
    c, reloj = nuevo()
    c.registrar_rechazo("ana", "999111222")
    reloj.t += 5
    c.registrar_rechazo("beto", "999111222")
    reloj.t += 1
    r = c.resolver_ya("999111222")
    assert (r.usuario_id, r.metodo) == (None, "empate")


def test_la_cabecera_gasta_el_aviso_de_ese_cliente():
    c, reloj = nuevo(**{"987000001": "ana"})
    c.registrar_rechazo("ana", "999111222")
    assert c.resolver_ya("999111222", diversion="<sip:987000001@x>").metodo == "cabecera"
    # La siguiente llamada del mismo número, sin cabecera, no se le pega a Ana.
    assert c.resolver_ya("999111222").metodo == "sin_dato"


def test_desvio_de_quien_no_es_cliente():
    c, _ = nuevo(**{"987000001": "ana"})
    assert c.resolver_ya("999111222", diversion="<sip:955555555@x>").metodo == "ajeno"


def test_todas_las_preguntas_de_una_llamada_dan_el_mismo_cliente():
    async def prueba():
        c, _ = nuevo()
        c.registrar_rechazo("ana", "999111222")
        return [(await c.de_llamada("1766.1", "999111222")).usuario_id for _ in range(4)], c
    clientes, c = asyncio.run(prueba())
    assert clientes == ["ana"] * 4
    assert c.recordada("1766.2") is None


def test_empate_va_al_portero_generico():
    c, reloj = nuevo()
    c.registrar_rechazo("ana", "999111222")
    reloj.t += 0.3
    c.registrar_rechazo("beto", "999111222")
    r = c.resolver_ya("999111222")
    assert (r.usuario_id, r.metodo) == (None, "empate")


def test_numero_oculto_usa_solo_la_hora():
    c, _ = nuevo()
    c.registrar_rechazo("ana", "")
    r = c.resolver_ya("anonymous")
    assert (r.usuario_id, r.metodo) == ("ana", "plan_b_oculto")


def test_aviso_que_llega_tarde():
    async def prueba():
        c, _ = nuevo()

        async def app_lenta():
            await asyncio.sleep(0.05)
            c.registrar_rechazo("ana", "999111222")

        asyncio.create_task(app_lenta())
        return await c.resolver("999111222", espera_s=1.0)

    assert asyncio.run(prueba()).usuario_id == "ana"


def test_aviso_que_no_llega():
    c, _ = nuevo()
    r = asyncio.run(c.resolver("999111222", espera_s=0.05))
    assert (r.usuario_id, r.metodo) == (None, "sin_dato")


def test_api_rechazo():
    from fastapi.testclient import TestClient

    from app import main
    from app.correlacion import correlador

    main.config.api_token = "secreto"
    cli = TestClient(main.api)
    assert cli.post("/rechazo", json={"numero": "999111222"}).status_code == 401
    assert cli.post("/rechazo", json={"numero": "999111222"}, headers={"X-Token": "secreto"}).status_code == 200
    assert correlador.resolver_ya("999111222").usuario_id == main.config.titular_id
