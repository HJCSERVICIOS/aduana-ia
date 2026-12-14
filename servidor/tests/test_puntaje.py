from datetime import datetime

from app.horario import LIMA, es_feriado, horario_prohibido
from app.puntaje import (
    Accion, Categoria, ConfigUsuario, SenalesConversacion, SenalesPrevias, evaluar,
)

CFG = ConfigUsuario(palabras_permitidas=["pedido", "obra"], palabras_bloqueadas=["préstamo"])


def conv(cat, conf=0.9, **kw):
    return SenalesConversacion(categoria=cat, confianza=conf, **kw)


def test_lista_blanca_pasa_directo():
    r = evaluar(SenalesPrevias(en_lista_blanca=True), conv(Categoria.COBRANZA), CFG)
    assert r.accion == Accion.TRANSFERIR


def test_cliente_con_pedido_pasa():
    r = evaluar(SenalesPrevias(), conv(Categoria.CLIENTE, texto="es por el pedido de adoquines",
                                       prueba_conocimiento="aprobada"), CFG)
    assert r.accion == Accion.TRANSFERIR and r.puntaje == 0


def test_desconocido_vago_va_a_sala_de_espera():
    r = evaluar(SenalesPrevias(), conv(Categoria.DESCONOCIDO, 0.3, eufemismo=True,
                                       prueba_conocimiento="fallida"), CFG)
    assert r.accion == Accion.SALA_ESPERA


def test_cobranza_clasica_se_trolea():
    r = evaluar(SenalesPrevias(llamadas_hoy_al_usuario=3),
                conv(Categoria.COBRANZA, nombre_formal=True, eufemismo=True, silencio_inicial_ms=1500), CFG)
    assert r.puntaje >= 61 and r.accion == Accion.PIRATA


def test_cobranza_modo_escudo_si_usuario_no_quiere_trolear():
    cfg = ConfigUsuario(trolear_cobranza=False)
    r = evaluar(SenalesPrevias(llamadas_hoy_al_usuario=3),
                conv(Categoria.COBRANZA, nombre_formal=True, eufemismo=True, silencio_inicial_ms=1500), cfg)
    assert r.accion == Accion.ESCUDO


def test_poca_confianza_nunca_trolea_va_a_buzon():
    r = evaluar(SenalesPrevias(reportes_spam=3), conv(Categoria.VENTA, conf=0.4, eufemismo=True), CFG)
    assert r.puntaje >= 61 and r.accion == Accion.BUZON


def test_estafa_que_pide_dni():
    r = evaluar(SenalesPrevias(), conv(Categoria.ESTAFA, pide_dni=True), CFG)
    assert r.accion == Accion.PIRATA


def test_spam_sin_troleo_cuelga():
    r = evaluar(SenalesPrevias(reportes_spam=5), conv(Categoria.VENTA), ConfigUsuario(trolear_spam=False))
    assert r.accion == Accion.COLGAR


def test_infraccion_horario_cobranza():
    r = evaluar(SenalesPrevias(horario_prohibido=True), conv(Categoria.COBRANZA), CFG)
    assert r.infraccion_horario


def test_palabra_bloqueada_suma():
    a = evaluar(SenalesPrevias(), conv(Categoria.DESCONOCIDO, 0.5, texto="un préstamo"), CFG)
    b = evaluar(SenalesPrevias(), conv(Categoria.DESCONOCIDO, 0.5, texto="hola"), CFG)
    assert a.puntaje - b.puntaje == 30


def test_horario_prohibido():
    assert horario_prohibido(datetime(2026, 12, 11, 21, 0, tzinfo=LIMA))      # viernes 9 pm
    assert not horario_prohibido(datetime(2026, 12, 11, 10, 0, tzinfo=LIMA))  # viernes 10 am
    assert horario_prohibido(datetime(2026, 12, 12, 10, 0, tzinfo=LIMA))      # sábado
    assert horario_prohibido(datetime(2026, 7, 28, 10, 0, tzinfo=LIMA))       # Fiestas Patrias
    assert es_feriado(datetime(2027, 3, 26).date())                          # Viernes Santo 2027
