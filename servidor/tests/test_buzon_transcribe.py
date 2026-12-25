"""Buzón real: la grabación se transcribe al colgar y queda como recado, cita o emergencia (Héctor 25-dic)."""

import asyncio
from datetime import datetime

from secretaria import buzon
from secretaria.libreta import LIMA, LibretaMemoria
from secretaria.modelos import Ficha

AHORA = datetime(2026, 12, 21, 20, 30, tzinfo=LIMA)   # lunes 8:30 pm, fuera de horario


def ficha(**kw):
    return Ficha(**{**dict(cliente_id="doc-1", negocio="Consultorio", profesional="el doctor Pérez",
                           nombre="Juan Pérez", movil="987654321", plan="vip_59", rubro="médico"), **kw})


class Avisos:
    def __init__(self):
        self.ev = []

    async def enviar(self, evento, datos):
        self.ev.append((evento, datos))


def grabar(tmp_path, monkeypatch, nombre="doc-1-944111222-1766370000.wav", bytes_=40000):
    monkeypatch.setattr(buzon, "CARPETA", str(tmp_path))
    (tmp_path / nombre).write_bytes(b"RIFF" + b"\0" * bytes_)
    return nombre


def correr(lib, av, archivo, dicho):
    async def falso(_k, _f, audio, _a):
        assert audio.startswith(b"RIFF")
        return buzon.leer(dicho)
    return asyncio.run(buzon.procesar(lib, av, "k", "doc-1", "944111222", archivo, AHORA, transcribir_fn=falso))


def test_recado_queda_para_el_resumen(tmp_path, monkeypatch):
    lib, av = LibretaMemoria([ficha()]), Avisos()
    a = grabar(tmp_path, monkeypatch)
    r = correr(lib, av, a, '{"texto": "Hola, soy Carmen Suárez, que el doctor me llame por mis análisis, mi número '
                           'es 955 222 333", "nombre": "Carmen Suárez", "celular": "955 222 333", '
                           '"mensaje": "que la llame por sus análisis", "cita": ""}')
    ll = lib.llamadas[-1]
    assert ll.accion == "buzon" and ll.nombre == "Carmen Suárez"
    assert "dejó en el buzón: que la llame por sus análisis" in ll.detalle and "955222333" in ll.detalle
    assert av.ev == []   # modo «resumen de la noche»: no se le escribe al instante
    assert r["transcripcion"]["celular"] == "955222333"


def test_aviso_al_instante_con_la_grabacion(tmp_path, monkeypatch):
    lib, av = LibretaMemoria([ficha(modo_aviso="inmediato")]), Avisos()
    a = grabar(tmp_path, monkeypatch)
    correr(lib, av, a, '{"texto": "Soy Rosa, llámeme", "nombre": "Rosa Díaz", "celular": "", "mensaje": "que la llame", "cita": ""}')
    ev, d = av.ev[-1]
    assert ev == "secretaria_mensaje" and "Rosa Díaz" in d["texto"] and "llámeme" in d["texto"]
    assert d["celular"] == "987654321" and d["celular_de_quien_llamo"] == "944111222"


def test_pide_cita_se_separa_y_se_consulta(tmp_path, monkeypatch):
    lib, av = LibretaMemoria([ficha(horario={"mie": ["09:00-13:00"]}, minutos_por_cita=30)]), Avisos()
    a = grabar(tmp_path, monkeypatch)
    correr(lib, av, a, '{"texto": "quiero una cita el miércoles a las 10", "nombre": "Luis Rojas", "celular": "", '
                       '"mensaje": "quiere una cita", "cita": "2026-12-23T10:00"}')
    assert lib.citas and lib.citas[0].inicio.hour == 10
    assert "cita pedida en el buzón" in lib.llamadas[-1].detalle


def test_emergencia_en_el_buzon_avisa_al_instante(tmp_path, monkeypatch):
    lib, av = LibretaMemoria([ficha()]), Avisos()
    a = grabar(tmp_path, monkeypatch)
    correr(lib, av, a, '{"texto": "doctor, a mi papá lo llevaron al hospital", "nombre": "", '
                       '"celular": "", "mensaje": "a su papá lo llevaron al hospital", "cita": ""}')
    assert any(e == "secretaria_emergencia" for e, _ in av.ev) and lib.llamadas[-1].urgente


def test_colgo_sin_hablar_o_archivo_raro(tmp_path, monkeypatch):
    lib, av = LibretaMemoria([ficha()]), Avisos()
    a = grabar(tmp_path, monkeypatch, bytes_=100)
    r = asyncio.run(buzon.procesar(lib, av, "k", "doc-1", "944111222", a, AHORA))
    assert r["vacio"] and lib.llamadas[-1].detalle == "colgó sin dejar mensaje"
    r = asyncio.run(buzon.procesar(lib, av, "k", "doc-1", "944", "../../etc/passwd", AHORA))
    assert r["vacio"]   # nunca lee fuera de la carpeta del buzón


def test_si_gemini_falla_igual_queda_anotado(tmp_path, monkeypatch):
    lib, av = LibretaMemoria([ficha()]), Avisos()
    a = grabar(tmp_path, monkeypatch)

    async def roto(*_):
        raise RuntimeError("503")
    asyncio.run(buzon.procesar(lib, av, "k", "doc-1", "944111222", a, AHORA, transcribir_fn=roto))
    assert "no pude transcribir" in lib.llamadas[-1].detalle


def test_asterisk_avisa_al_colgar():
    conf = open("asterisk/extensions.conf").read()
    bloque = conf[conf.index("[secretaria-buzon]"):conf.index("[desde-secretaria]")]
    assert "exten => h,1" in bloque and "/secretaria/buzon/listo" in bloque and "${BUZON_ARCHIVO}" in bloque


def test_cita_en_hora_ocupada_no_se_pierde(tmp_path, monkeypatch):
    lib, av = LibretaMemoria([ficha(horario={"mie": ["09:00-13:00"]})]), Avisos()
    a = grabar(tmp_path, monkeypatch)
    correr(lib, av, a, '{"texto": "cita el miércoles a las 7 de la noche", "nombre": "Luis Rojas", "celular": "", '
                       '"mensaje": "quiere una cita", "cita": "2026-12-23T19:00"}')
    d = lib.llamadas[-1].detalle
    assert "no está libre" in d and "dejó en el buzón: quiere una cita" in d


def test_saludo_propio_por_cliente_y_se_rehace_si_cambia(tmp_path, monkeypatch):
    monkeypatch.setattr(buzon, "CARPETA_SALUDOS", str(tmp_path))
    dichos = []

    async def falso(texto, voz, wav):
        dichos.append(texto)
        open(wav, "wb").write(b"RIFF")
        return True
    f = ficha(profesional="el doctor Pérez")
    r1 = asyncio.run(buzon.saludo(f, "fuera_de_horario", falso))
    assert r1.startswith("anuncios/buzon/doc-1-") and "El doctor Pérez no está disponible en este momento" in dichos[0]
    assert asyncio.run(buzon.saludo(f, "fuera_de_horario", falso)) == r1 and len(dichos) == 1   # no se regraba
    r2 = asyncio.run(buzon.saludo(f, "vacaciones", falso))
    assert r2 != r1 and "de vacaciones" in dichos[-1]
    assert len(list(tmp_path.iterdir())) == 1       # el viejo se borró

    async def roto(*_):
        return False
    assert asyncio.run(buzon.saludo(ficha(cliente_id="otro"), "", roto)) == buzon.SALUDO_FIJO
