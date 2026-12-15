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
