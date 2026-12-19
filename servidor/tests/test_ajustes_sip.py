"""Todas las conexiones SIP del proceso comparten puerto, interfaz y tope (pipecat 1 motor por proceso)."""
from app.config import CABECERAS_SIP, Config


def test_bot_y_secretaria_piden_lo_mismo():
    cfg = Config()
    cfg.llamadas_simultaneas, cfg.secretaria_ranuras, cfg.secretario_ranuras, cfg.abuelos_ranuras = 2, 2, 1, 1
    a = cfg.ajustes_sip()
    assert a == {"net_interface": None, "sip_port": cfg.sip_puerto_local,
                 "expose_headers": CABECERAS_SIP, "max_concurrent_calls": 6}


def test_minimo_dos_llamadas():
    cfg = Config()
    cfg.llamadas_simultaneas, cfg.secretaria_ranuras, cfg.secretario_ranuras, cfg.abuelos_ranuras = 1, 0, 0, 0
    assert cfg.ajustes_sip()["max_concurrent_calls"] == 2


def test_cabeceras_del_dialplan_estan_expuestas():
    import re
    from pathlib import Path
    texto = (Path(__file__).resolve().parents[1] / "asterisk" / "extensions.conf").read_text(encoding="utf-8")
    usadas = set(re.findall(r"PJSIP_HEADER\(add,(X-[A-Za-z-]+)\)", texto))
    assert usadas <= set(CABECERAS_SIP)
