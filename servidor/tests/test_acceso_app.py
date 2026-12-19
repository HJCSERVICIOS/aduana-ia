"""Entrada a la app de Secretaria VIP con celular + código por WhatsApp, y descarga de la APK."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from secretaria.acceso_app import CODIGOS_POR_VENTANA, INTENTOS_CODIGO, Accesos

T0 = datetime(2026, 12, 16, 15, 0, tzinfo=timezone.utc)


def test_codigo_correcto_da_llave_una_sola_vez():
    a = Accesos("pimienta")
    cod = a.pedir_codigo("987654321", "medico-1", ahora=T0)
    assert cod and len(cod) == 6 and cod.isdigit()
    llave, s = a.entrar("987654321", cod, "Samsung", ahora=T0)
    assert s.cliente_id == "medico-1" and a.sesion(llave, ahora=T0).celular == "987654321"
    assert a.entrar("987654321", cod, ahora=T0) is None          # ya se usó


def test_no_cliente_no_recibe_codigo():
    assert Accesos("p").pedir_codigo("987654321", None, ahora=T0) is None


def test_codigo_vence_y_tiene_intentos_limitados():
    a = Accesos("p")
    cod = a.pedir_codigo("987654321", "c", ahora=T0)
    assert a.entrar("987654321", cod, ahora=T0 + timedelta(minutes=6)) is None
    cod = a.pedir_codigo("987654321", "c", ahora=T0)
    malo = "000000" if cod != "000000" else "111111"
    for _ in range(INTENTOS_CODIGO):
        assert a.entrar("987654321", malo, ahora=T0) is None
    assert a.entrar("987654321", cod, ahora=T0) is None          # se bloqueó aunque ahora acierte


def test_tope_de_codigos_por_celular_y_por_ip():
    a = Accesos("p")
    for _ in range(CODIGOS_POR_VENTANA):
        assert a.pedir_codigo("987654321", "c", ahora=T0)
    assert a.pedir_codigo("987654321", "c", ahora=T0) is None
    assert a.pedir_codigo("987654321", "c", ahora=T0 + timedelta(minutes=16))
    b = Accesos("p")
    for i in range(10):
        b.pedir_codigo(f"98765432{i}", "c", ip="1.2.3.4", ahora=T0)
    assert b.pedir_codigo("911111111", "c", ip="1.2.3.4", ahora=T0) is None


def test_sesion_vence_y_cerrar_todas():
    a = Accesos("p")
    llaves = []
    for cel in ("987654321", "987654322"):
        llaves.append(a.entrar(cel, a.pedir_codigo(cel, "c", ahora=T0), ahora=T0)[0])
    assert a.sesion(llaves[0], ahora=T0 + timedelta(days=31)) is None
    assert a.cerrar_todas("c") == 1 and a.sesion(llaves[1], ahora=T0) is None


@pytest.fixture
def cliente_api(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from secretaria.libreta import LibretaMemoria
    from secretaria.modelos import Ficha

    enviados = []

    class Avisos:
        async def enviar(self, evento, datos):
            enviados.append((evento, datos))

    (tmp_path / "secretaria-vip.apk").write_bytes(b"PK\x03\x04apk")
    (tmp_path / "version.json").write_text(json.dumps({"version_codigo": 2, "version_nombre": "0.2.0"}))
    monkeypatch.setattr("secretaria.api_app.config.descargas_dir", str(tmp_path))
    ficha = Ficha(cliente_id="medico-1", negocio="Consultorio", profesional="el doctor Pérez",
                  nombre="Pedro Pérez", movil="987654321")
    from fastapi import FastAPI

    from secretaria.api_app import crear_router
    app = FastAPI()
    app.include_router(crear_router({"libreta": LibretaMemoria([ficha]), "avisos": Avisos()}))
    yield TestClient(app), enviados


def test_api_entrar_con_codigo_de_whatsapp(cliente_api):
    cli, enviados = cliente_api
    r = cli.post("/app/codigo", json={"celular": "+51 987 654 321"})
    otro = cli.post("/app/codigo", json={"celular": "912345678"})
    assert r.json() == otro.json()                          # no revela quién es cliente
    assert [e for e, _ in enviados] == ["app_codigo"]
    cod = enviados[0][1]["codigo"]
    assert cli.post("/app/entrar", json={"celular": "987654321", "codigo": "x"}).status_code == 401
    llave = cli.post("/app/entrar", json={"celular": "987654321", "codigo": cod}).json()["llave"]
    assert cli.get("/app/yo").status_code == 401
    cab = {"Authorization": f"Bearer {llave}"}
    assert cli.get("/app/yo", headers=cab).json()["nombre"] == "Pedro Pérez"
    assert cli.post("/app/salir", headers=cab).status_code == 200
    assert cli.get("/app/yo", headers=cab).status_code == 401


def test_api_celular_invalido(cliente_api):
    cli, _ = cliente_api
    assert cli.post("/app/codigo", json={"celular": "123"}).status_code == 400


def test_api_descarga_y_version(cliente_api):
    cli, _ = cliente_api
    r = cli.get("/app/secretaria-vip.apk")
    assert r.status_code == 200 and r.headers["content-type"] == "application/vnd.android.package-archive"
    assert cli.get("/app/version").json()["version_codigo"] == 2
    assert "Permitir de esta fuente" in cli.get("/app/descargar").text


def test_activacion_por_voz_nombre_modelos_y_orden(tmp_path, monkeypatch):
    """«Secretaria Laura»: la app pide la frase y los modelos, cambia el nombre y manda la orden ya en texto."""
    import hashlib

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from secretaria import api as api_secretaria
    from secretaria.api_app import crear_router
    from secretaria.libreta import LibretaMemoria
    from secretaria.modelos import Ficha

    carpeta = tmp_path / "modelos"
    carpeta.mkdir()
    (carpeta / "silero_vad.onnx").write_bytes(b"vad")
    (tmp_path / "secreto.txt").write_text("no")
    (carpeta / "modelos.json").write_text(json.dumps({"archivos": [
        {"archivo": "silero_vad.onnx", "sha256": hashlib.sha256(b"vad").hexdigest(), "bytes": 3}]}))
    monkeypatch.setattr("secretaria.api_app.config.descargas_dir", str(tmp_path))

    codigos = []

    class Avisos:
        async def enviar(self, evento, datos):
            if evento == "app_codigo":
                codigos.append(datos["codigo"])

    ficha = Ficha(cliente_id="medico-1", negocio="Consultorio", profesional="el doctor Pérez",
                  nombre="Pedro Pérez", movil="987654321", plan="vip_75")
    otra = Ficha(cliente_id="otro", negocio="Otro", profesional="Otro", movil="912345678")
    estado = {"libreta": LibretaMemoria([ficha, otra]), "avisos": Avisos()}
    app = FastAPI()
    app.include_router(api_secretaria.crear_router(estado, lambda _t: None, lambda: None))
    app.include_router(crear_router(estado))
    cli = TestClient(app)
    cli.post("/app/codigo", json={"celular": "987654321"})
    cab = {"Authorization": f"Bearer {cli.post('/app/entrar', json={'celular': '987654321', 'codigo': codigos[0]}).json()['llave']}"}

    assert cli.get("/app/activacion").status_code == 401
    a = cli.get("/app/activacion", headers=cab).json()
    assert a["palabra"] == "secretaria" and a["nombre"] == "" and a["modelos"][0]["archivo"] == "silero_vad.onnx"
    assert cli.get("/app/modelos/silero_vad.onnx").content == b"vad"
    assert cli.get("/app/modelos/secreto.txt").status_code == 404           # solo los de la lista
    assert cli.get("/app/modelos/..%2Fsecreto.txt").status_code == 404

    assert cli.post("/app/nombre-asistente", json={"nombre": "no sé"}, headers=cab).status_code == 400
    r = cli.post("/app/nombre-asistente", json={"nombre": "que se llame Laura"}, headers=cab).json()
    assert r["frase"] == "secretaria Laura" and "Laura" in r["respuesta"]

    assert cli.post("/app/orden", json={"texto": "  "}, headers=cab).status_code == 400
    assert cli.post("/app/orden", json={"texto": "recuérdame llamar a Pedro Ruiz a las 3"}).status_code == 401
    r = cli.post("/app/orden", json={"texto": "recuérdame llamar a Pedro Ruiz a las 3 de la tarde"}, headers=cab)
    assert r.status_code == 200 and "entendí" in r.json()["respuesta"], r.text
