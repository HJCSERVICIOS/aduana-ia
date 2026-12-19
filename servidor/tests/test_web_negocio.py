"""La secretaria aprende de la web del negocio: lectura segura (anti-SSRF), resumen y aprobación por WhatsApp."""

import asyncio
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest

from secretaria import web_negocio as wn
from secretaria.libreta import LibretaMemoria
from secretaria.modelos import Ficha

LIMA = ZoneInfo("America/Lima")
AHORA = datetime(2026, 12, 19, 10, 0, tzinfo=LIMA)


def correr(c):
    return asyncio.run(c)


def ficha(**kw):
    return Ficha(**{**dict(cliente_id="dent-1", negocio="Clínica Sonrisa", profesional="la doctora Ríos",
                           plan="vip_59"), **kw})


PORTADA = """<html><head><title>Clínica Sonrisa</title><script>alert(1)</script>
<meta name="description" content="Odontología en Miraflores"></head><body>
<nav><a href="/servicios">Nuestros servicios</a> <a href="/precios.html">Tarifas</a>
<a href="https://otro-sitio.com/precios">Afuera</a> <a href="/blog/post-1">Blog</a>
<a href="mailto:a@b.pe">Correo</a> <a href="/brochure.pdf">Precios PDF</a></nav>
<p>Atendemos de lunes a sábado de 9 a 7.</p><p>Av. Larco 123, Miraflores</p></body></html>"""


class SitioFalso:
    def __init__(self, paginas):
        self.paginas, self.pedidos = paginas, []

    def __call__(self, req: httpx.Request):
        self.pedidos.append((req.headers["host"], req.url.path, req.extensions.get("sni_hostname")))
        r = self.paginas.get(req.url.path)
        if r is None:
            return httpx.Response(404)
        if isinstance(r, tuple):
            return httpx.Response(r[0], headers=r[1])
        return httpx.Response(200, text=r, headers={"content-type": "text/html; charset=utf-8"})


@pytest.fixture
def sitio(monkeypatch):
    falso = SitioFalso({"/": PORTADA, "/servicios": "<p>Limpieza dental. Ortodoncia.</p>",
                        "/precios.html": "<p>Limpieza: S/ 80</p>"})
    ips = {"clinicasonrisa.pe": "93.184.216.34", "interno.pe": "10.0.0.5"}

    async def resolver(host, puerto):
        ip = ips.get(host, "93.184.216.34")
        if not wn.ip_publica(ip):
            raise wn.WebNoPermitida(f"{host} no es una dirección pública")
        return ip

    monkeypatch.setattr(wn, "resolver", resolver)
    monkeypatch.setattr(wn, "_cliente_http", lambda: httpx.AsyncClient(transport=httpx.MockTransport(falso)))
    return falso


def test_normalizar_url():
    assert wn.normalizar_url("www.clinica.pe") == "https://www.clinica.pe/"
    assert wn.normalizar_url("«http://Clinica.PE/precios».") == "http://clinica.pe/precios"
    assert wn.normalizar_url("ftp://x.pe") == "" and wn.normalizar_url("") == ""
    assert wn.normalizar_url("https://usuario:clave@x.pe") == ""


def test_solo_ips_publicas():
    for ip in ("127.0.0.1", "10.1.2.3", "172.16.1.1", "192.168.0.5", "169.254.169.254", "::1", "0.0.0.0",
               "::ffff:127.0.0.1", "fd00::1", "100.64.0.1"):
        assert not wn.ip_publica(ip), ip
    assert wn.ip_publica("93.184.216.34") and wn.ip_publica("2606:2800:220:1:248:1893:25c8:1946")


def test_resolver_de_verdad_bloquea_localhost():
    with pytest.raises(wn.WebNoPermitida):
        correr(wn.resolver("localhost", 443))


def test_html_a_texto_y_enlaces():
    texto, enlaces = wn.html_a_texto(PORTADA)
    assert "alert" not in texto and "Odontología en Miraflores" in texto and "Av. Larco 123" in texto
    assert texto.startswith("Clínica Sonrisa")
    utiles = wn.enlaces_utiles("https://www.clinicasonrisa.pe/", enlaces)
    assert utiles == ["https://www.clinicasonrisa.pe/servicios", "https://www.clinicasonrisa.pe/precios.html"]


def test_lee_portada_y_paginas_utiles_conectando_a_la_ip_revisada(sitio):
    paginas = correr(wn.leer_sitio("clinicasonrisa.pe"))
    assert [u for u, _ in paginas] == ["https://clinicasonrisa.pe/", "https://clinicasonrisa.pe/servicios",
                                       "https://clinicasonrisa.pe/precios.html"]
    assert "Ortodoncia" in paginas[1][1] and "S/ 80" in paginas[2][1]
    assert all(h == "clinicasonrisa.pe" and sni == "clinicasonrisa.pe" for h, _, sni in sitio.pedidos)


def test_redireccion_a_red_interna_se_bloquea(sitio):
    sitio.paginas["/"] = (302, {"location": "http://interno.pe/admin"})
    with pytest.raises(wn.WebNoPermitida):
        correr(wn.leer_sitio("clinicasonrisa.pe"))


def test_puerto_raro_y_no_html_se_bloquean(sitio):
    with pytest.raises(wn.WebNoPermitida):
        correr(wn.leer_sitio("https://clinicasonrisa.pe:8080/"))
    sitio.paginas["/"] = (200, {"content-type": "application/octet-stream"})
    with pytest.raises(wn.WebNoPermitida):
        correr(wn.leer_sitio("clinicasonrisa.pe"))


def test_limpiar_recorta_y_filtra():
    d = wn.limpiar({"servicios": ["x" * 500, "", "Ortodoncia"], "preguntas": [{"p": "¿Atienden sábados?"}, "basura",
                                                                              {"p": "¿Seguros?", "r": "Rímac y Pacífico"}]})
    assert len(d["servicios"]) == 2 and len(d["servicios"][0]) == 120
    assert d["preguntas"] == [{"p": "¿Seguros?", "r": "Rímac y Pacífico"}]
    assert wn.vacio(wn.limpiar({})) and not wn.vacio(d)


DATOS = wn.limpiar({"servicios": ["Limpieza dental", "Ortodoncia"], "precios": ["Limpieza: S/ 80"],
                    "horario": "lunes a sábado de 9 a 7", "direccion": "Av. Larco 123, Miraflores",
                    "preguntas": [{"p": "¿Aceptan EPS?", "r": "Sí, Rímac y Pacífico"}]})


def test_whatsapp_lee_pregunta_y_guarda(monkeypatch, sitio):
    async def resumir(api_key, modelo, paginas):
        assert any("S/ 80" in t for _, t in paginas)
        return DATOS
    monkeypatch.setattr(wn, "resumir", resumir)
    f = ficha()
    lib = LibretaMemoria([f])
    assert correr(wn.responder(lib, None, f, "hola", AHORA, "k", "m")) is None
    r = correr(wn.responder(lib, None, f, "aprende de mi web", AHORA, "k", "m"))
    assert "dirección de su web" in r["respuesta"]
    r = correr(wn.responder(lib, None, f, "Aprende de mi página web clinicasonrisa.pe", AHORA, "k", "m"))
    assert "Limpieza: S/ 80" in r["respuesta"] and "¿Lo guardo" in r["respuesta"]
    assert not f.aprendido_web and f.web_pendiente
    r = correr(wn.responder(lib, None, f, "sí", AHORA + timedelta(minutes=2), "k", "m"))
    assert "Guardado" in r["respuesta"] and f.aprendido_web["datos"] == DATOS and not f.web_pendiente
    assert f.direccion == "Av. Larco 123, Miraflores" and f.web == "https://clinicasonrisa.pe/"
    from secretaria.prompts import instrucciones
    p = instrucciones(f)
    assert "Limpieza: S/ 80" in p and "¿Aceptan EPS? → Sí, Rímac y Pacífico" in p and "NO lo inventes" in p
    r = correr(wn.responder(lib, None, f, "olvida mi web", AHORA, "k", "m"))
    assert "olvidé" in r["respuesta"] and not f.aprendido_web and "Limpieza: S/ 80" not in instrucciones(f)


def test_si_viejo_no_guarda(monkeypatch):
    f = ficha(web_pendiente={"url": "https://x.pe/", "datos": DATOS, "fecha": AHORA.isoformat()})
    lib = LibretaMemoria([f])
    assert correr(wn.responder(lib, None, f, "sí", AHORA + timedelta(hours=25), "k", "m")) is None
    assert not f.aprendido_web


def test_web_privada_se_rechaza_por_whatsapp(sitio):
    f = ficha()
    r = correr(wn.responder(LibretaMemoria([f]), None, f, "mi web es http://interno.pe", AHORA, "k", "m"))
    assert "No pude leer esa web" in r["respuesta"] and not f.web_pendiente


def test_actualizacion_mensual_solo_avisa_si_cambio(monkeypatch):
    enviados = []

    class Avisos:
        async def enviar(self, evento, datos):
            enviados.append(evento)

    nuevos = dict(DATOS, precios=["Limpieza: S/ 90"])
    actual = {"datos": DATOS}

    async def aprender(url, api_key, modelo):
        return wn.Leido(url, actual["datos"])
    monkeypatch.setattr(wn, "aprender", aprender)
    f = ficha()
    wn.guardar(f, wn.Leido("https://x.pe/", DATOS), AHORA)
    lib = LibretaMemoria([f, ficha(cliente_id="sin-web")])
    assert correr(wn.actualizar_todas(lib, Avisos(), "k", "m", AHORA)) == {"revisadas": 1, "cambiaron": 0, "fallaron": 0}
    actual["datos"] = nuevos
    assert correr(wn.actualizar_todas(lib, Avisos(), "k", "m", AHORA))["cambiaron"] == 1
    assert enviados == ["secretaria_web_actualizada"] and f.aprendido_web["datos"]["precios"] == ["Limpieza: S/ 90"]
