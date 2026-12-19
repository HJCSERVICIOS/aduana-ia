"""Pasar la llamada en vivo CON AVISO: WhatsApp + «marque 1», y si no contesta vuelve con la secretaria."""

import asyncio
from pathlib import Path

from secretaria import transferencia
from secretaria.libreta import LibretaMemoria
from secretaria.modelos import Ficha

RAIZ = Path(__file__).resolve().parents[1]


def correr(c):
    return asyncio.run(c)


def ficha(**kw):
    return Ficha(**{**dict(cliente_id="abogado-1", negocio="Estudio Pérez", profesional="el doctor Pérez",
                           movil="977725034", plan="vip_59", transferir="consultar"), **kw})


class P:
    def __init__(self, **a):
        self.arguments, self.res = a, None

    async def result_callback(self, r):
        self.res = r


class Avisos:
    def __init__(self):
        self.eventos = []

    async def enviar(self, evento, datos):
        self.eventos.append((evento, datos))


class Transporte:
    refer = None

    async def sip_refer(self, datos):
        self.refer = datos


def sesion(f, monkeypatch):
    from secretaria import llamada
    dormir = asyncio.sleep
    monkeypatch.setattr(llamada.asyncio, "sleep", lambda *_: dormir(0))
    s = llamada.SesionSecretaria(cfg=None, libreta=LibretaMemoria([f]), avisos=Avisos())
    s.ficha, s.numero, s.nombre, s.transport = f, "955000111", "Juan García", Transporte()
    return s


def test_registro_vence_y_solo_ids_validos(monkeypatch):
    transferencia.PENDIENTES.clear()
    transferencia.registrar("abc123def456", "abogado-1", "Juan García", "su sentencia", "955000111")
    assert transferencia.buscar("abc123def456")["nombre"] == "Juan García"
    assert transferencia.buscar("../../etc") is None and transferencia.buscar("") is None
    assert transferencia.marcar("abc123def456", "NOANSWER")["estado"] == "noanswer"
    assert transferencia.marcar("abc123def456", "aceptada")["estado"] == "noanswer"   # el primer resultado manda
    t0 = transferencia.PENDIENTES["abc123def456"]["creado"]
    monkeypatch.setattr(transferencia.time, "time", lambda: t0 + transferencia.VIGENCIA_S + 1)
    assert transferencia.buscar("abc123def456") is None


def test_pasa_con_aviso_por_whatsapp_y_refer_con_id(monkeypatch):
    transferencia.PENDIENTES.clear()
    s = sesion(ficha(), monkeypatch)
    p = P(motivo="quiere saber de su sentencia")
    correr(s.h_transferir(p))
    correr(asyncio.sleep(0))
    assert p.res["estado"] == "transfiriendo" and s.transferida
    assert s.transport.refer["toEndPoint"] == f"sip:avisar-{s.id}@127.0.0.1"
    datos = transferencia.buscar(s.id)
    assert datos["motivo"] == "quiere saber de su sentencia" and datos["estado"] == "llamando"


def test_whatsapp_dice_quien_y_para_que():
    t = transferencia.texto_whatsapp(ficha(), {"nombre": "Juan García", "motivo": "su sentencia", "numero": "955000111"})
    assert "Juan García (955 000 111): su sentencia" in t and "marque 1" in t


def test_nadie_no_pasa_y_la_vuelta_no_reintenta(monkeypatch):
    transferencia.PENDIENTES.clear()
    s = sesion(ficha(transferir="nadie"), monkeypatch)
    p = P()
    correr(s.h_transferir(p))
    assert "error" in p.res and s.transport.refer is None
    s = sesion(ficha(), monkeypatch)
    s.vuelta = True
    p = P()
    correr(s.h_transferir(p))
    assert "error" in p.res and s.transport.refer is None


def test_la_llamada_vuelve_sin_saludar_de_nuevo(monkeypatch):
    dormir = asyncio.sleep
    transferencia.PENDIENTES.clear()
    f = ficha()
    transferencia.registrar("abc123def456", f.cliente_id, "Juan García", "su sentencia", "955000111")
    s = sesion(f, monkeypatch)
    s.nombre = ""
    dichos = []

    async def decir(texto, responder=True):
        dichos.append(texto)
    s.decir_sistema = decir
    s.corte = lambda *_: dormir(0)
    correr(s.preparar(f.cliente_id, "955000111", vuelta="abc123def456"))
    assert s.vuelta and s.nombre == "Juan García"
    assert any("VUELVE LA LLAMADA de Juan García" in d and "NO saludes" in d for d in dichos)
    # una vuelta con id de OTRO cliente no se acepta
    transferencia.registrar("fff000fff000", "otro-cliente", "X Y", "", "")
    s2 = sesion(f, monkeypatch)
    s2.decir_sistema, s2.corte = decir, (lambda *_: dormir(0))
    correr(s2.preparar(f.cliente_id, "955000111", vuelta="fff000fff000"))
    assert not s2.vuelta


def test_politica_por_whatsapp_y_prompt():
    from secretaria.prompts import instrucciones
    f = ficha(transferir="urgentes")
    assert "decide en vivo" in transferencia.responder(f, "Pásame las llamadas") and f.transferir == "consultar"
    assert "Déjeme ver si puede atenderle" in instrucciones(f)
    assert transferencia.responder(f, "no me pases llamadas") and f.transferir == "nadie"
    assert transferencia.responder(f, "solo pásame a mi familia") and f.transferir == "urgentes"
    assert transferencia.responder(f, "hola") == ""


def test_rutas_de_asterisk_solo_locales():
    from fastapi.testclient import TestClient

    from app import main
    transferencia.PENDIENTES.clear()
    main.estado["libreta"] = LibretaMemoria([ficha()])
    try:
        lejos = TestClient(main.api, client=("8.8.8.8", 5000))
        assert lejos.get("/secretaria/transferencia/movil", params={"llamada": "abc123def456"}).status_code == 403
        cli = TestClient(main.api)
        assert cli.get("/secretaria/transferencia/movil", params={"llamada": "abc123def456"}).text == ""
        transferencia.registrar("abc123def456", "abogado-1", "Juan García", "", "")
        assert cli.get("/secretaria/transferencia/movil", params={"llamada": "abc123def456"}).text == "977725034"
        assert cli.get("/secretaria/transferencia/anuncio", params={"llamada": "abc123def456"}).text == ""
        r = cli.get("/secretaria/transferencia/resultado", params={"llamada": "abc123def456", "estado": "rechazada"})
        assert r.text == "rechazada"
        assert cli.get("/secretaria/transferencia/movil", params={"llamada": "abc123def456"}).text == ""   # ya no
    finally:
        main.estado["libreta"] = None


def test_dialplan_avisa_y_devuelve_la_llamada():
    d = (RAIZ / "asterisk" / "extensions.conf").read_text()
    assert "exten => _avisar-.,1" in d and "U(anunciar-transferencia^${LLAMADA})" in d
    assert "[anunciar-transferencia]" in d and "GOSUB_RESULT=ABORT" in d
    assert "X-Secretaria-Vuelta" in d and "Set(__SECRETARIA_VUELTA=${LLAMADA})" in d
    # sale con el número de la central (antibucle) y el celular lo da el servidor, no la secretaria
    inicio = d.index("exten => _avisar-.")
    bloque = d[inicio:d.index("\n\n", inicio)]
    assert "CALLERID(num)=${NUMERO_ADUANA}" in bloque and "/secretaria/transferencia/movil" in bloque
