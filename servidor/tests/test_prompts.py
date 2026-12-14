import asyncio

from app.almacen import AlmacenMemoria, RegistroLlamada, normalizar
from app.personajes import PERSONAJES
from app.prompts import instrucciones_sistema


def test_todos_los_personajes_generan_prompt():
    for clave in PERSONAJES:
        for nivel in (0, 1):
            p = instrucciones_sistema("Héctor", clave, nivel)
            assert "REGLAS DE ORO" in p and PERSONAJES[clave].nombre in p
            assert ("CRIOLLO" in p) == (nivel == 1)


def test_normalizar_numero():
    assert normalizar("sip:+51999111222@troncal.pe") == "999111222"
    assert normalizar("<sip:014567890@1.2.3.4>") == "014567890"
    assert normalizar("sip:+5114567890@x") == "014567890"


def test_reputacion_en_memoria():
    async def caso():
        a = AlmacenMemoria()
        for u in ("u1", "u2", "u3", "u4", "u5"):
            await a.registrar_llegada("999111222", u)
        await a.guardar_llamada(RegistroLlamada("u1", "999111223", "venta", 90, "pirata", []))
        await a.guardar_llamada(RegistroLlamada("u1", "999111224", "venta", 90, "pirata", []))
        r = await a.reputacion("999111222", "u1")
        assert r.usuarios_distintos_ultima_hora == 5
        assert r.vecinos_spam == 2
    asyncio.run(caso())
