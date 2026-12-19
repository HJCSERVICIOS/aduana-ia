import pytest


@pytest.fixture(autouse=True)
def _simulador_sin_clave(monkeypatch):
    """Las pruebas no deben depender del .env de la VPS: sin clave del simulador, salvo la prueba que la pone."""
    monkeypatch.delenv("SIMULADOR_CLAVE", raising=False)
