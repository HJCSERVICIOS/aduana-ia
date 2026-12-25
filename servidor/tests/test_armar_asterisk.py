"""armar_asterisk: llena las plantillas con el .env y rechaza datos peligrosos."""

from herramientas import armar_asterisk as aa

BUENO = {"IP_PUBLICA": "203.0.113.10", "TRONCAL_HOST": "sip.zadarma.com", "TRONCAL_USUARIO": "123456",
         "TRONCAL_CLAVE": "clave-Larga.1", "SIP_PASSWORD": "otraClave", "MOVIL_TITULAR": "999888777",
         "NUMERO_ADUANA": "016401234"}


def test_detecta_faltantes_y_caracteres_peligrosos():
    assert aa.problemas(BUENO) == []
    assert "falta NUMERO_ADUANA" in aa.problemas({**BUENO, "NUMERO_ADUANA": ""})
    assert "falta SIP_PASSWORD" in aa.problemas({**BUENO, "SIP_PASSWORD": "cambia-esta-clave"})
    # un ; o salto de línea permitiría inyectar configuración en Asterisk
    assert aa.problemas({**BUENO, "TRONCAL_CLAVE": "x;\n[malo]"})


def test_arma_sin_huecos(tmp_path, monkeypatch):
    monkeypatch.setattr(aa, "SALIDA", tmp_path / "generado")
    hechos = aa.armar(BUENO)
    assert len(hechos) == len(aa.ARCHIVOS)
    for p in hechos:
        assert not aa.HUECO.search(p.read_text())
    assert "password=clave-Larga.1" in (tmp_path / "generado" / "pjsip.conf").read_text()


def test_modo_prueba_sin_troncal(tmp_path, monkeypatch):
    monkeypatch.setattr(aa, "SALIDA", tmp_path / "generado")
    env = {k: v for k, v in BUENO.items() if not k.startswith("TRONCAL_")}
    assert any("CLAVE_PRUEBA" in m for m in aa.problemas(env))         # ni troncal ni prueba
    assert aa.problemas({**env, "CLAVE_PRUEBA": "corta"})              # clave muy corta
    env["CLAVE_PRUEBA"] = "x" * 24
    assert aa.problemas(env) == []
    aa.armar(env)
    pjsip = (tmp_path / "generado" / "pjsip.conf").read_text()
    assert "[prueba]" in pjsip and "[troncal]" not in pjsip
    assert not aa.HUECO.search(pjsip)


def test_sin_clave_de_prueba_no_hay_acceso_de_prueba(tmp_path, monkeypatch):
    monkeypatch.setattr(aa, "SALIDA", tmp_path / "generado")
    aa.armar(BUENO)
    pjsip = (tmp_path / "generado" / "pjsip.conf").read_text()
    assert "[troncal]" in pjsip and "[prueba]" not in pjsip


def test_numero_de_secretaria_es_opcional(tmp_path, monkeypatch):
    monkeypatch.setattr(aa, "SALIDA", tmp_path / "generado")
    aa.armar(BUENO)
    ext = (tmp_path / "generado" / "extensions.conf").read_text()
    assert "NUMERO_SECRETARIA=ninguno" in ext
    assert aa.problemas({**BUENO, "SECRETARIA_NUMERO": "01;[malo]"})
    env = {**BUENO, "SECRETARIA_NUMERO": "01 765-4321"}
    assert aa.problemas(env) == []
    aa.armar(env)
    ext = (tmp_path / "generado" / "extensions.conf").read_text()
    assert "NUMERO_SECRETARIA=017654321" in ext
    assert "negocio=${NEGOCIO}" in ext
