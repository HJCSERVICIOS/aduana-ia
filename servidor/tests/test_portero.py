"""Etapa 1: portero de 0-6 s, tope de troleos IA y escenas de los abuelitos."""

import csv
import random
from pathlib import Path

from app.config import EMERGENCIAS_PERU
from app.portero import (
    DESPEDIDAS, ESCENAS, INTERRUPCIONES, OFRECIMIENTO, PAR_NO_ESTAMOS, PAUSA, SALUDOS, CUELGUES,
    ContadorTroleos, Medicion, armar_escena, decidir, para_playback,
)

RAIZ = Path(__file__).resolve().parents[1]


def d(numero="999111222", hablo=True, ms=1500, reportes=0, troleos=0, negra=(), blanca=()):
    return decidir(numero, Medicion(hablo, ms), emergencias=list(EMERGENCIAS_PERU),
                   lista_blanca=list(blanca), lista_negra=list(negra),
                   reportes_spam=reportes, troleos_mes=troleos).accion


def test_nadie_habla_se_cuelga():
    assert d(hablo=False, ms=6000) == "colgar"


def test_habla_tarde_es_marcador():
    assert d(ms=4500) == "colgar"


def test_persona_que_habla_enseguida_va_a_recepcion():
    assert d(ms=1200) == "ia"
    # Saludo largo de una persona real ("buenas tardes, le habla...") no se cuelga.
    assert d(ms=3500) == "ia"


def test_emergencia_y_lista_blanca_pasan_aunque_callen():
    assert d(numero="105", hablo=False) == "pasar"
    assert d(numero="988777666", hablo=False, blanca=["988777666"]) == "pasar"


def test_spam_conocido_se_trolea_hasta_el_tope():
    assert d(reportes=2, troleos=14) == "ia"
    assert d(reportes=2, troleos=15) == "grabado"
    assert d(negra=["999111222"], troleos=20) == "grabado"


def test_contador_por_usuario_y_mes():
    c = ContadorTroleos()
    for _ in range(15):
        c.sumar("ana", "2026-12")
    assert c.usados("ana", "2026-12") == 15
    assert c.usados("ana", "2027-01") == 0
    assert c.usados("beto", "2026-12") == 0


def test_escena_al_azar_y_bien_formada():
    vistas = set()
    for semilla in range(30):
        lista = armar_escena("prestamo", random.Random(semilla))
        assert lista[0] == OFRECIMIENTO["prestamo"]
        assert lista[-1] in DESPEDIDAS
        vistas.add(tuple(lista))
    assert len(vistas) > 20  # casi nunca se repite
    assert para_playback(["e101", "d01"]) == "aduana/e101&aduana/d01"


def test_todos_los_ids_estan_en_el_guion():
    with open(RAIZ / "guion" / "guion.csv", encoding="utf-8") as f:
        ids = {fila["id"] for fila in csv.DictReader(f)}
    usados = set(SALUDOS + CUELGUES + DESPEDIDAS + INTERRUPCIONES + PAR_NO_ESTAMOS + list(OFRECIMIENTO.values()))
    for partes in ESCENAS.values():
        usados |= set(partes)
    usados.add("p06")
    usados.add("p07")
    assert usados <= ids, usados - ids
    assert (RAIZ / "sonidos" / f"{PAUSA}.wav").exists()


def test_api_portero_solo_desde_el_vps():
    from fastapi.testclient import TestClient

    from app import main

    cli = TestClient(main.api)
    r = cli.get("/portero", params={"numero": "999111222", "hablo": 1, "ms": 1200})
    assert r.status_code == 200 and r.text == "ia"
    r = cli.get("/portero", params={"numero": "999111222", "hablo": 0, "ms": 6000})
    assert r.text == "colgar"
    assert "aduana/" in cli.get("/escena", params={"tema": "cobranza"}).text
    lejos = TestClient(main.api, client=("8.8.8.8", 5000))
    assert lejos.get("/portero").status_code == 403


def test_escena_grabada_usa_solo_audios_que_existen():
    from app.portero import armar_escena_grabada, RISAS_FINALES
    sonidos = RAIZ / "sonidos"
    for semilla in range(30):
        lista = armar_escena_grabada(random.Random(semilla))
        assert lista[-1] in RISAS_FINALES
        for i in lista:
            assert (sonidos / f"{i}.wav").exists(), i
