"""La central marca: timbrazo al jefe, emergencia y «llámala y dile» (Héctor 25-dic)."""

import asyncio

import pytest

from secretaria import marcador, salida
from secretaria.libreta import LibretaMemoria
from secretaria.modelos import Ficha, Recado


@pytest.fixture(autouse=True)
def carpetas(tmp_path, monkeypatch):
    monkeypatch.setattr(marcador, "CARPETA_SALIENTES", str(tmp_path / "salientes"))
    monkeypatch.setattr(marcador, "CARPETA_TMP", str(tmp_path / "tmp"))
    monkeypatch.setattr(marcador, "CARPETA_FRASES", str(tmp_path / "frases"))
    marcador._HISTORIAL.clear()
    marcador.PENDIENTES.clear()
    return tmp_path


def ficha():
    return Ficha(cliente_id="doc-1", negocio="Consultorio", profesional="el doctor Pérez", nombre="Juan Pérez",
                 movil="987654321", plan="vip_59", configurada=True)


async def grabar(texto, voz, wav):
    open(wav, "wb").write(texto.encode())
    return True


def call_files(tmp):
    d = tmp / "salientes"
    return {p.name: p.read_text() for p in d.iterdir()} if d.exists() else {}


def test_timbrazo_al_jefe_deja_la_llamada_para_asterisk(carpetas):
    m = marcador.Marcador(LibretaMemoria([ficha()]), grabar, troncal=True, prueba="")
    e = salida.armar("secretaria_timbrazo", {"cliente_id": "doc-1", "celular": "987654321", "n": 1, "segundos": 8,
                                             "si_contesta": "Doctor, escríbame hola al WhatsApp."}, ficha())[0]
    ident = asyncio.run(m.marcar(e))
    cf = call_files(carpetas)[f"{ident}.call"]
    assert "Channel: Local/987654321@salida-central" in cf and "Setvar: __MARCAR_ID=" + ident in cf
    assert "Context: secretaria-saliente" in cf and "__MARCAR_TIMBRE=8" in cf
    assert (carpetas / "frases" / f"{ident}.wav").read_text() == "Doctor, escríbame hola al WhatsApp."


def test_devolver_llamada_y_recado_entregado_al_contestar(carpetas):
    lib = LibretaMemoria([ficha()])
    rec = asyncio.run(lib.crear_recado(Recado(id="", cliente_id="doc-1", para_nombre="Rosa Díaz", texto="mañana a las 10")))
    m = marcador.Marcador(lib, grabar, troncal=True, prueba="")
    e = salida.armar("secretaria_devolver_llamada", {"cliente_id": "doc-1", "numero": "944111222", "nombre": "Rosa",
                                                     "dice": "Le llamo de parte del doctor Pérez: mañana a las 10.",
                                                     "recado_id": rec.id}, ficha())[0]
    ident = asyncio.run(m.marcar(e))
    assert "Local/944111222@salida-central" in call_files(carpetas)[f"{ident}.call"]
    assert asyncio.run(marcador.resultado(lib, ident, "ANSWER")) == "answer"
    assert lib._recados[rec.id].entregado


def test_no_contesto_borra_la_frase(carpetas):
    m = marcador.Marcador(None, grabar, troncal=True, prueba="")
    ident = asyncio.run(m.marcar(salida.Envio("central", "944111222", evento="secretaria_devolver_llamada",
                                              datos={"cliente_id": "doc-1", "dice": "hola"})))
    asyncio.run(marcador.resultado(None, ident, "NOANSWER"))
    assert not (carpetas / "frases" / f"{ident}.wav").exists()
    assert asyncio.run(marcador.resultado(None, "../../x", "ANSWER")) == ""


def test_seguros_numeros_tope_y_sin_troncal(carpetas):
    m = marcador.Marcador(None, grabar, troncal=True, prueba="")
    env = lambda n: salida.Envio("central", n, evento="secretaria_devolver_llamada",
                                 datos={"cliente_id": "doc-1", "dice": "hola"})
    assert asyncio.run(m.marcar(env("+1 900 555 0101"))) == ""       # fuera del Perú: nunca
    assert asyncio.run(m.marcar(env("0800 1234"))) == ""
    assert asyncio.run(m.marcar(env("944111222")))
    assert asyncio.run(m.marcar(env("944111222"))) == ""             # el mismo número otra vez al toque: no
    sin = marcador.Marcador(None, grabar, troncal=False, prueba="")
    assert asyncio.run(sin.marcar(env("955000111"))) == ""            # sin línea no se marca


def test_modo_prueba_va_al_robot_nunca_a_un_celular(carpetas):
    m = marcador.Marcador(None, grabar, troncal=False, prueba="robot")
    ident = asyncio.run(m.marcar(salida.Envio("central", "987654321", evento="secretaria_timbrazo",
                                              datos={"cliente_id": "doc-1", "si_contesta": "hola", "segundos": 8})))
    assert "Channel: Local/robot987654321@salida-central" in call_files(carpetas)[f"{ident}.call"]


def test_emergencia_dice_que_revise_su_whatsapp():
    e = salida.armar("secretaria_emergencia", {"cliente_id": "doc-1", "timbrar": True, "nombre": "Rosa",
                                               "motivo": "a su hijo lo llevaron al hospital"}, ficha())[0]
    t = marcador.frase(e)
    assert "emergencia" in t and "Rosa" in t and "hospital" in t and "WhatsApp" in t


def test_asterisk_tiene_los_contextos():
    conf = open("asterisk/extensions.conf").read()
    for x in ("[salida-central]", "[secretaria-saliente]", "[robot-contesta]", "exten => failed,1",
              "Dial(PJSIP/${EXTEN}@troncal,${MARCAR_TIMBRE})"):
        assert x in conf


def test_nunca_queda_un_archivo_a_medias_en_salientes(carpetas):
    marcador.escribir_call_file("abcdef123456", "987654321", 8)
    assert [p.name for p in (carpetas / "salientes").iterdir()] == ["abcdef123456.call"]
