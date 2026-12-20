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
