from app.avisos import Avisos
from app.config import Config
from secretaria.llamada import SesionSecretaria


def _s():
    s = SesionSecretaria(Config(), None, Avisos(""))
    s.numero = "922000002"
    return s


def test_guarda_lo_que_dijo_si_la_ia_no_anoto():
    s = _s()
    s.dicho = ["Mi nombre es Carla Mendoza.", "Que me llame cuando pueda."]
    s.mensaje_de_respaldo()
    assert s.mensajes and "Carla Mendoza" in s.mensajes[0]["mensaje"] and s.mensajes[0]["automatico"]


def test_no_duplica_si_ya_anoto_ni_con_solo_alo():
    s = _s()
    s.dicho = ["Aló"]
    s.mensaje_de_respaldo()
    assert not s.mensajes
    s.dicho = ["Mi nombre es Carla Mendoza, que me llame"]
    s.mensajes = [{"mensaje": "x"}]
    s.mensaje_de_respaldo()
    assert len(s.mensajes) == 1


# --- 20-dic, pruebas de contenido: «agenda» por WhatsApp y preguntas «¿llamó X?» ---

def test_consulta_llamo_nombre_y_urgente():
    from secretaria import consultas
    assert consultas.es_consulta("¿Llamó Ernesto García?")
    assert consultas.es_consulta("¿Llamó alguien urgente?")
    assert consultas.es_consulta("¿Cuántas llamadas tuve hoy?")
    assert not consultas.es_consulta("Llamó a Pedro y dile que venga")
    assert not consultas.es_consulta("Si me llama Carmen Suárez dile que su sentencia sale el jueves")


def test_consulta_en_la_manana_no_busca_a_en():
    from secretaria import consultas
    assert consultas._nombre_buscado(consultas._llano("¿Quién me llamó en la mañana?")) == ""
    assert consultas._nombre_buscado(consultas._llano("¿Llamó Ernesto García?")) == "ernesto garcia"


def test_ordenes_sin_ia_20_dic():
    from datetime import datetime
    from secretaria.agenda import LIMA
    from secretaria.ordenes_simples import interpretar
    a = datetime(2026, 12, 19, 23, 0, tzinfo=LIMA)
    o = interpretar("El 2 de enero tengo que ir al banco a renovar la tarjeta.", a)
    assert o[0].fecha == "2027-01-02"
    o = interpretar("Si llama Roberto Chávez dile que me espere, que yo lo llamo el lunes a las 10.", a)
    assert [x.tipo for x in o] == ["recado", "llamar"] and (o[1].fecha, o[1].hora) == ("2026-12-21", "10:00")
    o = interpretar("Mañana tengo que llamar a la clínica San Pablo para confirmar la operación.", a)
    assert "clínica" in o[0].texto and "San Pablo a San Pablo" not in o[0].texto
    o = interpretar("Borra el aviso, ya regresé.", a)
    assert o[0].tipo == "aviso" and o[0].texto == ""


def test_hermanos_con_pase_directo_no_se_pisan():
    import asyncio
    from secretaria.libreta import LibretaMemoria
    from secretaria.modelos import Ficha
    from secretaria.ordenes import Orden, aplicar
    f = Ficha(cliente_id="x", negocio="", profesional="el doctor Luis Ramos", nombre="Luis Ramos")
    asyncio.run(aplicar(LibretaMemoria([f]), f, [Orden("pase_directo", nombre="María Ramos (hija)"),
                                                 Orden("pase_directo", nombre="Juan Ramos (hijo)"),
                                                 Orden("trato", texto="Luis")]))
    assert len(f.pase_directo) == 2 and f.tratamiento == "nombre"


def test_hora_en_palabras_y_reintento_gemini():
    import asyncio
    from secretaria.ordenes_simples import _hora
    from secretaria.voz import generar
    assert _hora("Mañana a la una de la tarde tengo almuerzo") == "13:00"
    assert _hora("el viernes a las doce del día") == "12:00"

    class Error503(Exception):
        code = 503

    class Modelos:
        n = 0

        async def generate_content(self, **kw):
            Modelos.n += 1
            if Modelos.n == 1:
                raise Error503()
            return "ok"

    class Cliente:
        class aio:
            models = Modelos()

    import secretaria.voz as v
    dormir = asyncio.sleep
    v_asyncio = __import__("asyncio")
    v_asyncio.sleep = lambda *_: dormir(0)
    try:
        assert asyncio.run(generar(Cliente, model="x", contents=[])) == "ok"
    finally:
        v_asyncio.sleep = dormir
