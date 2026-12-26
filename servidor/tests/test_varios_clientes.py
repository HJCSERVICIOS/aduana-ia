"""Un número de Aduana para muchos clientes: nada de uno llega a otro (Héctor, 25-dic-2026)."""

import asyncio

import pytest
from fastapi.testclient import TestClient

from app import llamada, main
from app.almacen import AlmacenMemoria, Reputacion
from app.avisos import decisiones
from app.clientes import AlmacenAjustes, clientes
from app.planes import AlmacenPlanes
from app.puntaje import Accion, Resultado
from app.ventas import AlmacenVentas, ventas

ANA, BETO = "987000001", "987000002"
U_ANA, U_BETO = "cli-" + ANA, "cli-" + BETO
CALL_CENTER = "999111222"
MAESTRA = {"X-Token": "token-central"}


def corre(coro):
    return asyncio.run(coro)


@pytest.fixture
def cli(monkeypatch):
    c = main.config
    monkeypatch.setattr(c, "api_token", "token-central")
    monkeypatch.setattr(c, "titular_id", "hector")
    monkeypatch.setattr(c, "titular_nombre", "Héctor")
    monkeypatch.setattr(c, "movil_titular", "977725034")
    monkeypatch.setattr(c, "lista_blanca", ["944000000"])
    monkeypatch.setattr(main.planes, "almacen", AlmacenPlanes())
    monkeypatch.setattr(ventas, "almacen", AlmacenVentas())
    monkeypatch.setattr(clientes, "almacen", AlmacenAjustes())
    monkeypatch.setitem(main.estado, "almacen", AlmacenMemoria())
    monkeypatch.setitem(main.estado, "libreta", None)
    monkeypatch.setattr(main.correlador, "telefonos", {ANA: U_ANA, BETO: U_BETO, "977725034": "hector"})
    monkeypatch.setattr(main.correlador, "_avisos", [])
    monkeypatch.setattr(main.correlador, "_llamadas", {})
    cuentas = {ANA: ("Ana Ríos", "tok-ana"), BETO: ("Beto Paz", "tok-beto")}

    async def cuenta_de(token):
        return next(({"celular": cel, "usuario_id": "cli-" + cel} for cel, (_, t) in cuentas.items() if t == token), None)
    monkeypatch.setattr(ventas, "cuenta_de", cuenta_de)
    for cel, (nombre, _) in cuentas.items():
        ventas.almacen.datos["cuentas"][cel] = {"celular": cel, "usuario_id": "cli-" + cel, "venta": cel}
        ventas.almacen.datos["ventas"][cel] = {"id": cel, "nombre": nombre}
    return TestClient(main.api)


def desvio(cel):
    return f"<sip:+51{cel}@proveedor.pe>;reason=user-busy"


def portero(cli, id_, numero, cel="", **mas):
    return cli.get("/portero", params={"llamada": id_, "numero": numero, "hablo": 1, "ms": 900,
                                       "diversion": desvio(cel) if cel else "", **mas}).text


def movil(cli, id_):
    return cli.get("/cliente/movil", params={"llamada": id_}).text


def test_cada_llamada_va_al_celular_de_su_cliente(cli):
    cli.post("/ajustes", headers={"X-Token": "tok-ana"}, json={"lista_blanca": ["955000111"]})
    # El mismo número llama a los dos a la vez: solo está en la lista de Ana.
    assert portero(cli, "1.1", "955000111", ANA) == "pasar"
    assert portero(cli, "1.2", "955000111", BETO) == "ia"
    assert (movil(cli, "1.1"), movil(cli, "1.2")) == (ANA, BETO)
    assert portero(cli, "1.3", "105", "977725034") == "pasar"
    assert movil(cli, "1.3") == "977725034"


def test_los_ajustes_de_uno_no_cambian_los_de_otro(cli):
    ana, beto = {"X-Token": "tok-ana"}, {"X-Token": "tok-beto"}
    r = cli.post("/ajustes", headers=ana, json={"personaje": "chela", "lista_negra": ["+51 966 000 111"]})
    assert r.status_code == 200
    assert cli.get("/ajustes", headers=ana).json()["lista_negra"] == ["966000111"]
    de_beto = cli.get("/ajustes", headers=beto).json()
    assert (de_beto["personaje"], de_beto["lista_negra"]) == ("teofilo", [])
    assert de_beto["lista_blanca"] == []          # tampoco hereda la lista del .env, que es de Héctor
    assert cli.get("/ajustes", headers=MAESTRA).json()["lista_blanca"] == ["944000000"]
    assert cli.get("/ajustes", headers={"X-Token": "otro"}).status_code == 401
    suya = corre(clientes.config_de(U_ANA))
    assert (suya.titular_id, suya.titular_nombre, suya.telefono_titular, suya.personaje) == (U_ANA, "Ana", ANA, "chela")
    assert main.config.titular_nombre == "Héctor" and main.config.personaje != "chela"


def test_si_no_se_sabe_de_quien_es_no_va_a_nadie(cli):
    assert portero(cli, "2.1", "955000111", "911111111") == "colgar"      # desvió alguien que no es cliente
    assert portero(cli, "2.2", "105") == "colgar"                         # sin cabecera ni aviso de la app
    assert movil(cli, "2.1") == movil(cli, "2.2") == movil(cli, "no-existe") == "ninguno"
    assert TestClient(main.api, client=("8.8.8.8", 5000)).get("/cliente/movil").status_code == 403


def test_sin_cabecera_el_aviso_de_la_app_dura_toda_la_llamada(cli):
    """La central pregunta 4 veces por la misma llamada; antes, a la segunda ya no sabía de quién era."""
    cli.post("/rechazo", headers={"X-Token": "tok-beto"}, json={"numero": "955000111"})
    p = {"llamada": "3.1", "numero": "955000111"}
    cli.get("/saludo", params=p), cli.get("/aviso", params=p)
    assert portero(cli, "3.1", "955000111") == "ia"
    assert movil(cli, "3.1") == BETO


def test_el_mismo_call_center_a_dos_clientes_sin_cabecera(cli):
    for t in ("tok-ana", "tok-beto"):
        cli.post("/rechazo", headers={"X-Token": t}, json={"numero": CALL_CENTER})
    assert portero(cli, "4.1", CALL_CENTER) == "colgar"
    assert movil(cli, "4.1") == "ninguno"


def test_con_un_solo_cliente_no_hace_falta_la_cabecera(cli, monkeypatch):
    monkeypatch.setattr(main.correlador, "telefonos", {ANA: U_ANA})
    assert portero(cli, "5.1", "955000111") == "ia"
    assert movil(cli, "5.1") == ANA


class Avisos:
    def __init__(self):
        self.dichos = []

    async def enviar(self, evento, datos):
        self.dichos.append((evento, datos))


class Params:
    def __init__(self, **a):
        self.arguments = a

    async def result_callback(self, _r):
        pass


def test_avisos_historial_y_decision_son_del_cliente(cli):
    async def prueba():
        avisos, almacen = Avisos(), AlmacenMemoria()
        s = llamada.SesionLlamada(main.config, almacen, avisos, "", Reputacion())
        s.de_cliente(await clientes.config_de(U_BETO))     # la ranura era de nadie; entra una llamada de Beto
        s.preparar("955000111", Reputacion())
        await s.h_mensaje(Params(mensaje="que lo llame"))
        await s.h_consultar(Params(resumen="un amigo"))
        assert not decisiones.es_de(s.id, ANA) and decisiones.es_de(s.id, BETO)
        cuerpo = {"decision": "si", "celular": "51" + ANA}
        assert cli.post(f"/decision/{s.id}", headers=MAESTRA, json=cuerpo).status_code == 404
        s.resultado = Resultado(10, Accion.BUZON, [])
        s.transcripcion = lambda _c: ""
        await s.cerrar(None, None)
        assert {(d["para"], d["usuario_id"]) for _, d in avisos.dichos} == {(BETO, U_BETO)}
        assert [e for e, _ in avisos.dichos] == ["mensaje", "sala_espera", "resumen"]
        assert [l["usuario_id"] for l in almacen.llamadas] == [U_BETO]
    corre(prueba())


def test_la_ia_habla_en_nombre_del_cliente():
    from app.gemini_perezoso import GeminiPerezoso
    g = GeminiPerezoso(api_key="x", settings=GeminiPerezoso.Settings(system_instruction="asistente de Héctor"))
    g.poner_libreto("Aoede", "asistente de Ana")
    assert g._settings.voice == "Aoede"
    assert g._settings.system_instruction == g._base_system_instruction == "asistente de Ana"


def test_los_ajustes_sobreviven_al_reinicio(tmp_path):
    ruta = str(tmp_path / "ajustes.json")
    corre(AlmacenAjustes(ruta).guardar(U_ANA, {"personaje": "chela"}))
    assert corre(AlmacenAjustes(ruta).leer(U_ANA)) == {"personaje": "chela"}


def test_el_dialplan_no_marca_a_un_celular_fijo():
    d = (main.LEGAL.parent / "asterisk" / "extensions.conf").read_text("utf-8")
    assert "PJSIP/${MOVIL_TITULAR}" not in d
    lineas = d.splitlines()
    marcan = [i for i, l in enumerate(lineas) if "Dial(PJSIP/${GOSUB_RETVAL}@troncal" in l]
    assert len(marcan) == 3
    for i in marcan:
        previas = "\n".join(lineas[i - 7:i])
        assert "Gosub(movil-cliente,s,1)" in previas and "Set(CALLERID(num)=${NUMERO_SALIDA})" in previas
