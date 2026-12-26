"""Documentos legales de Secretaria VIP: publicados, aceptados antes de registrar y avisados en la llamada."""

import json
from datetime import datetime, timedelta

import pytest

from herramientas import armar_legal_secretaria as armar
from secretaria import activacion, legal, prompts, ruteo
from secretaria.libreta import LIMA
from secretaria.modelos import INSCRIPCION, PLANES, Ficha
from test_activacion import CEL, activar, ficha, m, pagar, registrar  # noqa: F401  (m es la fixture)

VENDEDOR = "955111222"
ALTA = "alta Juan Pérez, médico, 987654321, 12345678"


def wa(m, texto):  # noqa: F811
    return m.c.post("/secretaria/vendedor/whatsapp", json={"celular": VENDEDOR, "texto": texto}).json()["respuesta"]


# ---------------- los documentos ----------------

@pytest.mark.parametrize("clave", ["privacidad", "terminos"])
def test_la_pagina_publica_es_la_del_texto_vigente(m, clave):  # noqa: F811
    for ruta in (clave, clave + ".html"):
        r = m.c.get(f"/app/{ruta}")
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
        assert r.text == armar.pagina(clave)      # si falla: python3 -m herramientas.armar_legal_secretaria


def test_el_contrato_es_pdf_y_esta_al_dia(m):  # noqa: F811
    r = m.c.get("/app/contrato-encargo.pdf")
    assert r.status_code == 200 and r.content[:5] == b"%PDF-"
    assert armar.HUELLA.read_text().strip() == armar.huella()


def test_la_version_que_se_acepta_es_la_publicada():
    assert json.loads((armar.FUENTE / "datos.json").read_text(encoding="utf-8"))["version"] == legal.VERSION


# ---------------- nadie se registra sin aceptar ----------------

def test_pagina_del_vendedor_exige_la_casilla(m):  # noqa: F811
    datos = {"nombre": "Juan Pérez", "profesion": "Médico", "celular": CEL, "dni": "12345678", "plan": "vip_59"}
    assert m.c.post("/vender/clientes", headers=m.h, json=datos).status_code == 400
    assert not m.lib.fichas
    pagina = m.c.get("/vender").text
    casilla = pagina[pagina.index('id="n-acepto"') - 40:][:120]
    assert "required" in casilla and "checked" not in casilla


def test_panel_exige_aceptacion(m):  # noqa: F811
    base = {"cliente_id": "x", "negocio": "x", "nombre": "Juan Pérez", "movil": CEL, "dni": "12345678"}
    for valor in (None, False, "false", 1):
        r = m.c.post("/secretaria/fichas", json={**base, "acepto_terminos": valor})
        assert r.status_code == 400 and r.json()["detail"] == legal.FALTA_ACEPTAR
    assert m.c.post("/secretaria/fichas", json={**base, "acepto_terminos": True}).status_code == 200


def test_vendedor_por_whatsapp_confirma_antes(m):  # noqa: F811
    r = wa(m, ALTA)
    assert "/app/privacidad" in r and "/app/terminos" in r and "Juan Pérez ha leído y aceptado" in r
    assert not m.lib.fichas
    assert "No registré" in wa(m, "No, todavía")
    wa(m, "sí")
    assert not m.lib.fichas                      # el «no» la descartó
    wa(m, ALTA)
    assert "registré" in wa(m, "Sí.")
    a = ficha(m).aceptaciones
    assert len(a) == 1 and a[0]["medio"] == "vendedor MDP01 por WhatsApp" and a[0]["version"] == legal.VERSION


def test_la_confirmacion_vence_en_una_hora(m):  # noqa: F811
    wa(m, ALTA)
    hora, alta = m.estado["_altas"][VENDEDOR]
    m.estado["_altas"][VENDEDOR] = (hora - timedelta(hours=2), alta)
    assert "Mándeme el alta otra vez" in wa(m, "sí") and not m.lib.fichas


@pytest.mark.parametrize("texto, vale", [("sí", True), ("Sí, acepto", True), ("ok, si señorita", True), ("ACEPTO", True),
                                         ("sí, pero no los leyó", False), ("no", False), ("ok", False), ("", False)])
def test_solo_un_si_claro(texto, vale):
    assert legal.dijo_que_si(texto) is vale


def test_el_contrato_le_llega_al_registrarse(m):  # noqa: F811
    registrar(m)
    (d,) = m.buzon.de("secretaria_contrato")
    assert d["celular"] == CEL and "/app/contrato-encargo.pdf" in d["texto"]


def test_al_activar_acepta_el_propio_cliente(m):  # noqa: F811
    registrar(m)
    codigo = pagar(m)
    r = m.c.post("/app/activar", json={"celular": CEL, "codigo": codigo})
    assert r.status_code == 400 and activacion.por_pagar(ficha(m))      # sin la casilla no gasta el código
    assert activar(m, codigo).status_code == 200
    assert [a["medio"] for a in ficha(m).aceptaciones] == ["casilla en la página del vendedor MDP01", "app"]


def test_activar_por_whatsapp_tambien_queda_anotado(m):  # noqa: F811
    registrar(m)
    codigo = pagar(m)
    assert "confirma que leyó y acepta" in m.buzon.de("secretaria_codigo_activacion")[-1]["texto"]
    m.c.post("/secretaria/whatsapp", json={"cliente_id": "cli-" + CEL, "texto": codigo})
    assert ficha(m).aceptaciones[-1]["medio"] == "whatsapp"


# ---------------- los avisos ----------------

@pytest.mark.parametrize("propio", ["", "Consultorio Concha, buenos días."])
def test_toda_llamada_avisa_que_puede_ser_grabada(propio):
    f = Ficha(cliente_id="d", negocio="Consultorio", profesional="el doctor Carlos Concha", movil=CEL, saludo=propio,
              nombre_asistente="Laura")
    assert legal.AVISO_LLAMADA in prompts.instrucciones(f)
    s = legal.saludo(f)
    assert legal.AVISO_LLAMADA in s and (propio or "Laura, la asistente virtual del doctor Carlos Concha") in s
    assert len(s.split()) <= 40                  # menos de 15 segundos hablando


def test_el_buzon_avisa_que_graba():
    t = ruteo.mensaje_buzon(Ficha(cliente_id="d", negocio="x", profesional="el doctor Carlos Concha", movil=CEL), "horario")
    assert "asistente virtual" in t and "se graba" in t


def test_al_terminar_la_configuracion_se_avisa_lo_de_google():
    t = legal.al_configurar("Quedó así.")
    assert "Google" in t and all(x in t for x in ("Quedó así.", "/app/privacidad", "/app/terminos", "contrato-encargo.pdf"))


def test_repetir_la_aceptacion_no_la_duplica():
    f, ahora = Ficha(cliente_id="d", negocio="x", profesional="Ana", movil=CEL), datetime.now(LIMA)
    for _ in range(2):
        legal.aceptar(f, "app", ahora)
    assert len(f.aceptaciones) == 1


def test_la_inscripcion_se_dice_antes_de_aceptar(m):  # noqa: F811
    for texto in (wa(m, ALTA), legal.pregunta_al_cliente("Ana Ríos")):
        assert "S/ 50.00 de activación asistida" in texto and "activación asistida no se devuelve" in texto
    t = m.c.get("/app/terminos").text
    pagina = m.c.get("/vender").text
    assert pagina.index('id="n-insc"') < pagina.index("La activación asistida no se devuelve") < pagina.index('id="n-acepto"')
    for plan in ("vip_79", "vip_99", "ilimitado"):       # los precios de los Términos son los que se cobran
        assert all(f"S/&nbsp;{x:.2f}<" in t for x in (PLANES[plan]["precio"], PLANES[plan]["precio"] + INSCRIPCION))
    assert f"S/ {INSCRIPCION:.2f}" in t and "La activación asistida de S/ 50.00 no se devuelve" in t
