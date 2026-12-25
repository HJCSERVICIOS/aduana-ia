"""Post-llamada: pito sobre datos personales y revisión humana."""

import asyncio
import json
import subprocess
import wave

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from comun import grabaciones
from postllamada import servicio
from postllamada.pitar import Palabra, Tramo, comando_ffmpeg, tramos_sensibles


def frase(texto: str) -> list[Palabra]:
    return [Palabra(t, i * 0.5, i * 0.5 + 0.4) for i, t in enumerate(texto.split())]


def motivos(texto):
    pal = frase(texto)
    tapadas = []
    for t in tramos_sensibles(pal):
        tapadas += [p.texto for p in pal if t.inicio <= p.inicio and p.fin <= t.fin]
    return tapadas


def test_tapa_dni_y_numero_dictado():
    tap = motivos("su DNI es 45678912 y el celular nueve ocho siete seis")
    assert "45678912" in tap
    assert {"nueve", "ocho", "siete", "seis"} <= set(tap)
    assert "celular" not in tap


def test_tapa_nombre_y_empresa():
    tap = motivos("buenas tardes le habla Rosa Quispe del banco Interbank por su deuda")
    assert {"Rosa", "Quispe", "Interbank"} <= set(tap)
    assert "deuda" not in tap and "tardes" not in tap


def test_tapa_correo():
    assert "cobranza@empresa.pe" in motivos("escriba a cobranza@empresa.pe por favor")


def test_no_tapa_conversacion_normal():
    assert motivos("aló sí dígame qué desea joven") == []


def test_une_tramos_seguidos():
    tramos = tramos_sensibles(frase("me llamo Juan Carlos Pérez"))
    assert len(tramos) == 1


def _tono(ruta, segundos=3, rate=16000):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    f"sine=frequency=300:sample_rate={rate}:duration={segundos}", str(ruta)], check=True)


def test_ffmpeg_pone_pito_y_mantiene_duracion(tmp_path):
    entrada, salida = tmp_path / "e.wav", tmp_path / "s.wav"
    _tono(entrada)
    subprocess.run(comando_ffmpeg(str(entrada), str(salida), [Tramo(1.0, 1.5, "nombre")]), check=True)
    with wave.open(str(salida)) as w:
        assert w.getnchannels() == 1
        assert abs(w.getnframes() / w.getframerate() - 3) < 0.1


# ---------- Servicio ----------

@pytest.fixture
def cliente(tmp_path, monkeypatch):
    monkeypatch.setattr(servicio, "CARPETA_GRABACIONES", tmp_path / "grab")
    monkeypatch.setattr(servicio, "CARPETA_REVISION", tmp_path / "rev")
    monkeypatch.setattr(servicio, "URL_PUBLICA", "https://api.ejemplo.pe")
    monkeypatch.setenv("API_TOKEN", "secreto")
    monkeypatch.setenv("GRABACIONES_CLAVE", Fernet.generate_key().decode())
    monkeypatch.setenv("N8N_WEBHOOK_URL", "")
    (tmp_path / "grab").mkdir()
    return TestClient(servicio.app)


def test_procesar_rechaza_rutas_raras(cliente):
    for archivo in ("../etc/passwd", "a/b.wav.cif", "x.mp3", "x.wav", "...wav.cif"):
        assert cliente.post("/procesar", json={"archivo": archivo}).status_code in (400, 404)


def test_flujo_completo(cliente, monkeypatch, tmp_path):
    _tono(tmp_path / "grab" / "abc123.wav")
    assert grabaciones.cifrar_sueltas(tmp_path / "grab") == 1
    avisos = []

    async def avisar(e):
        avisos.append(e)
    monkeypatch.setattr(servicio, "_avisar", avisar)
    monkeypatch.setattr(servicio, "transcribir",
                        lambda ruta: frase("le habla Rosa Quispe del banco BCP"))

    r = cliente.post("/procesar", json={"archivo": "abc123.wav.cif", "categoria": "cobranza"})
    assert r.status_code == 200
    pend = tmp_path / "rev" / "pendientes" / "abc123"
    ficha = json.loads((pend / "ficha.json").read_text())
    assert "Rosa" not in ficha["texto"] and "[pito]" in ficha["texto"]
    assert avisos[0]["evento"] == "revision" and avisos[0]["pitos"] >= 1
    ruta = avisos[0]["escuchar"].removeprefix("https://api.ejemplo.pe")
    assert not list(tmp_path.rglob("*.wav"))          # en disco no queda ningún audio abierto

    # Escuchar: con firma sí, sin firma no.
    assert cliente.get("/revision/abc123/audio?f=malo").status_code == 401
    r = cliente.get(ruta)
    assert r.status_code == 200 and r.content[:4] == b"RIFF"
    assert cliente.get(ruta, headers={"Range": "bytes=0-1"}).status_code == 206   # así lo pide el iPhone
    # Alargar el vencimiento rompe la firma, y un enlace vencido no abre.
    assert cliente.get(ruta.replace("v=", "v=9")).status_code == 401
    assert cliente.get(f"/revision/abc123/audio?v=1000&f={servicio.firma('abc123', 1000)}").status_code == 410

    # Decidir: sin token no; con token se mueve a aprobados.
    assert cliente.post("/revision/abc123", json={"decision": "aprobar"}).status_code == 401
    r = cliente.post("/revision/abc123", json={"decision": "aprobar"}, headers={"X-Token": "secreto"})
    assert r.json()["estado"] == "aprobados"
    assert (tmp_path / "rev" / "aprobados" / "abc123" / "audio.wav.cif").is_file()
    assert not pend.exists()
    # Ya no se puede escuchar desde el enlace ni volver a decidir.
    assert cliente.get(ruta).status_code == 404
    r = cliente.post("/revision/abc123", json={"decision": "descartar"}, headers={"X-Token": "secreto"})
    assert r.status_code == 404


def test_descartar_borra_el_audio(cliente, tmp_path):
    pend = tmp_path / "rev" / "pendientes" / "abc"
    grabaciones.guardar(pend / "audio.wav.cif", b"RIFF")
    r = cliente.post("/revision/abc", json={"decision": "descartar"}, headers={"X-Token": "secreto"})
    assert r.json()["estado"] == "descartados"
    assert not list((tmp_path / "rev").rglob("audio*"))
