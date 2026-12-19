"""Google Calendar: enlace firmado, token cifrado, horas ocupadas y citas que aparecen al instante."""

import asyncio
import json
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import httpx
import pytest
from cryptography.fernet import Fernet

from secretaria import agenda, google_calendar as gc
from secretaria.libreta import LibretaMemoria
from secretaria.modelos import Ficha

LIMA = ZoneInfo("America/Lima")
LUNES_8AM = datetime(2026, 12, 14, 8, 0, tzinfo=LIMA)


def correr(c):
    return asyncio.run(c)


def ficha(**kw):
    base = dict(cliente_id="medico-1", negocio="Consultorio", profesional="el doctor Ríos",
                horario={"lun": ["09:00-12:00"]}, minutos_por_cita=60, plan="vip_59")
    return Ficha(**{**base, **kw})


class GoogleFalso:
    """Imita a Google: token, freeBusy y eventos. Guarda lo que le pidieron."""

    def __init__(self, ocupado=(), falla=False):
        self.ocupado, self.falla = list(ocupado), falla
        self.eventos: dict[str, dict] = {}
        self.pedidos: list[tuple[str, str]] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.pedidos.append((req.method, req.url.path))
        if self.falla:
            raise httpx.ConnectTimeout("sin red")
        if req.url.path == "/token":
            datos = parse_qs(req.content.decode())
            if datos["grant_type"] == ["authorization_code"]:
                return httpx.Response(200, json={"refresh_token": "r-123", "access_token": "a", "expires_in": 3600,
                                                 "scope": gc.ALCANCES})
            assert datos["refresh_token"] == ["r-123"]
            return httpx.Response(200, json={"access_token": "a-1", "expires_in": 3600})
        if req.url.path == "/revoke":
            assert parse_qs(req.content.decode())["token"] == ["r-123"]
            return httpx.Response(200)
        assert req.headers.get("Authorization") == "Bearer a-1"
        if req.url.path.endswith("/freeBusy"):
            return httpx.Response(200, json={"calendars": {"primary": {"busy": self.ocupado}}})
        if req.method == "POST":
            ev = json.loads(req.content)
            if ev["id"] in self.eventos:
                return httpx.Response(409)
            self.eventos[ev["id"]] = ev
            return httpx.Response(200, json=ev)
        eid = req.url.path.rsplit("/", 1)[1]
        if req.method == "PUT":
            self.eventos[eid] = json.loads(req.content)
            return httpx.Response(200)
        if req.method == "DELETE":
            return httpx.Response(204 if self.eventos.pop(eid, None) else 410)
        return httpx.Response(404)


@pytest.fixture
def google(monkeypatch):
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "id")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "sec")
    monkeypatch.setenv("SECRETARIA_CLAVE_GOOGLE", Fernet.generate_key().decode())
    monkeypatch.setenv("SECRETARIA_URL_PUBLICA", "https://aduana.ejemplo.pe")
    falso = GoogleFalso()
    monkeypatch.setattr(gc, "_cliente_http", lambda timeout=0: httpx.AsyncClient(transport=httpx.MockTransport(falso)))
    gc._accesos.clear()
    return falso


def test_sin_configurar_no_hace_nada(monkeypatch):
    for v in ("GOOGLE_OAUTH_CLIENT_ID", "SECRETARIA_CLAVE_GOOGLE"):
        monkeypatch.delenv(v, raising=False)
    f = ficha(google_token="algo")
    assert not gc.disponible() and not gc.conectado(f)
    assert correr(gc.ocupado(f, LUNES_8AM, LUNES_8AM + timedelta(days=1))) == []


def test_enlace_firmado_vence_y_no_se_puede_cambiar_de_cliente():
    e = gc.estado_firmado("medico-1", "secreto", ahora=1000)
    assert gc.leer_estado(e, "secreto", ahora=1000) == "medico-1"
    assert gc.leer_estado(e, "otro-secreto", ahora=1000) == ""
    assert gc.leer_estado(e, "secreto", ahora=1000 + gc.VIGENCIA_ENLACE_S + 1) == ""   # venció
    assert gc.leer_estado("basura!!", "secreto") == "" and gc.leer_estado(e, "") == ""
    import base64
    crudo = base64.urlsafe_b64decode(e + "=" * (-len(e) % 4)).decode().replace("medico-1", "medico-2")
    trucho = base64.urlsafe_b64encode(crudo.encode()).decode().rstrip("=")
    assert gc.leer_estado(trucho, "secreto", ahora=1000) == ""


def test_url_de_google_pide_solo_los_dos_permisos_chicos(google):
    q = parse_qs(urlparse(gc.url_google("est")).query)
    assert q["scope"] == [gc.ALCANCES] and "calendar.events.owned" in gc.ALCANCES
    assert "auth/calendar " not in gc.ALCANCES + " "      # nunca el permiso total
    assert q["redirect_uri"] == ["https://aduana.ejemplo.pe/secretaria/google/vuelta"]
    assert q["access_type"] == ["offline"] and q["state"] == ["est"]


def test_token_se_guarda_cifrado(google):
    guardado = correr(gc.canjear_codigo("codigo"))
    assert guardado and "r-123" not in guardado and gc.descifrar(guardado) == "r-123"


def test_no_ofrece_horas_ocupadas_en_google_y_pone_la_cita(google):
    google.ocupado = [{"start": "2026-12-14T14:00:00Z", "end": "2026-12-14T16:00:00Z"}]   # 9 a 11 de Lima
    f = ficha()
    gc.guardar_conexion(f, gc.cifrar("r-123"), LUNES_8AM)
    lib = LibretaMemoria([f])
    libres = correr(agenda.horarios_libres(lib, f, LUNES_8AM, dias=1))
    assert [t.hour for t in libres] == [11]
    assert correr(agenda.reservar(lib, f, LUNES_8AM.replace(hour=9), "Ana Paz", ahora=LUNES_8AM)) is None
    cita = correr(agenda.reservar(lib, f, LUNES_8AM.replace(hour=11), "Ana Paz", "999", "control",
                                  ahora=LUNES_8AM, por_confirmar=True))
    ev = google.eventos[gc.id_evento(f, cita.id)]
    assert ev["summary"].endswith("Ana Paz (por confirmar)") and "control" in ev["description"]
    assert ev["start"]["timeZone"] == "America/Lima"
    assert correr(gc.poner_cita(f, cita, por_confirmar=False))           # confirmada: 409 → PUT
    assert "(por confirmar)" not in google.eventos[gc.id_evento(f, cita.id)]["summary"]
    assert correr(gc.quitar_cita(f, cita.id)) and not google.eventos


def test_id_de_evento_es_valido_para_google():
    i = gc.id_evento(ficha(), "123")
    assert 5 <= len(i) <= 1024 and set(i) <= set("0123456789abcdefghijklmnopqrstuv")


def test_si_google_no_responde_la_agenda_sigue(monkeypatch, google):
    google.falla = True
    f = ficha()
    gc.guardar_conexion(f, gc.cifrar("r-123"), LUNES_8AM)
    lib = LibretaMemoria([f])
    assert len(correr(agenda.horarios_libres(lib, f, LUNES_8AM, dias=1))) == 3
    assert correr(agenda.reservar(lib, f, LUNES_8AM.replace(hour=9), "Ana Paz", ahora=LUNES_8AM))


def test_confirmar_y_rechazar_por_whatsapp_actualizan_google(google):
    from secretaria import respuestas

    class Avisos:
        async def enviar(self, *_):
            pass

    f = ficha(agendar="consultar", configurada=True)
    gc.guardar_conexion(f, gc.cifrar("r-123"), LUNES_8AM)
    lib = LibretaMemoria([f])
    cita, _ = correr(respuestas.pedir_cita(lib, Avisos(), f, "Ana Paz", "999", LUNES_8AM.replace(hour=10), "", LUNES_8AM))
    assert "(por confirmar)" in google.eventos[gc.id_evento(f, cita.id)]["summary"]
    correr(respuestas._confirmar(lib, Avisos(), f, "sí", LUNES_8AM))
    assert "(por confirmar)" not in google.eventos[gc.id_evento(f, cita.id)]["summary"]
    cita2, _ = correr(respuestas.pedir_cita(lib, Avisos(), f, "Luis Rey", "998", LUNES_8AM.replace(hour=11), "", LUNES_8AM))
    correr(respuestas._confirmar(lib, Avisos(), f, "no", LUNES_8AM))
    assert gc.id_evento(f, cita2.id) not in google.eventos


def test_rutas_conectar_y_vuelta(monkeypatch, google):
    from fastapi.testclient import TestClient

    from app import main
    from app.config import config

    monkeypatch.setattr(config, "api_token", "secreto")
    f = ficha()
    lib = LibretaMemoria([f])
    main.estado["libreta"] = lib
    try:
        cli = TestClient(main.api)
        r = cli.post("/secretaria/whatsapp", json={"cliente_id": "medico-1", "texto": "conectar google"},
                     headers={"X-Token": "secreto"})
        enlace = r.json()["respuesta"].split("\n")[1]
        assert enlace.startswith("https://aduana.ejemplo.pe/secretaria/google/conectar?e=")
        e = parse_qs(urlparse(enlace).query)["e"][0]
        r = cli.get("/secretaria/google/conectar", params={"e": e}, follow_redirects=False)
        assert r.status_code == 302 and r.headers["location"].startswith(gc.URL_AUTORIZAR)
        assert cli.get("/secretaria/google/conectar", params={"e": e + "x"}).status_code == 400
        assert cli.get("/secretaria/google/vuelta", params={"state": "malo", "code": "c"}).status_code == 400
        r = cli.get("/secretaria/google/vuelta", params={"state": e, "code": "c"})
        assert r.status_code == 200 and "Listo" in r.text
        guardada = correr(lib.ficha("medico-1"))
        assert gc.descifrar(guardada.google_token) == "r-123"
        r = cli.post("/secretaria/whatsapp", json={"cliente_id": "medico-1", "texto": "desconectar google"},
                     headers={"X-Token": "secreto"})
        assert "Desconecté" in r.json()["respuesta"] and not correr(lib.ficha("medico-1")).google_token
    finally:
        main.estado["libreta"] = None
