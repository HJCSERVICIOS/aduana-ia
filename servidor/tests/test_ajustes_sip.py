"""Todas las conexiones SIP del proceso comparten puerto, interfaz y tope (pipecat 1 motor por proceso)."""
from app.config import Config


def test_bot_y_secretaria_piden_lo_mismo():
    cfg = Config()
    cfg.llamadas_simultaneas, cfg.secretaria_ranuras, cfg.secretario_ranuras = 2, 2, 1
    a = cfg.ajustes_sip()
    assert a == {"net_interface": "lo", "sip_port": cfg.sip_puerto_local, "max_concurrent_calls": 5}


def test_minimo_dos_llamadas():
    cfg = Config()
    cfg.llamadas_simultaneas, cfg.secretaria_ranuras, cfg.secretario_ranuras = 1, 0, 0
    assert cfg.ajustes_sip()["max_concurrent_calls"] == 2
