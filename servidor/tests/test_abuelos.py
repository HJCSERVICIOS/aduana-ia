"""Turnos de los abuelitos grabados: callarse si hablan encima y esperar 2 s de silencio."""
import asyncio

import numpy as np

from app import abuelos
from app.abuelos import Abuelitos, Oido, leer


def tramo(voz: bool) -> bytes:
    a = np.full(160, 3000 if voz else 5, dtype=np.int16)
    a[::2] *= -1
    return a.tobytes()


def test_oido_detecta_voz_y_silencio():
    o = Oido()
    t = 0.0
    for _ in range(10):
        t += 0.02
        o.escuchar(tramo(True), 8000, t)
    assert o.hablando
    for _ in range(20):
        t += 0.02
        o.escuchar(tramo(False), 8000, t)
    assert not o.hablando
    assert abs(o.callado_hace(t) - 0.4) < 0.05


def test_audios_existen():
    for n in ["p06", "f01", "f40", "risa-final-a"]:
        assert len(leer(n)) > 1000


def test_espera_dos_segundos_tras_callarse(monkeypatch):
    monkeypatch.setattr(abuelos, "SILENCIO_PARA_RESPONDER", 0.2)
    monkeypatch.setattr(abuelos, "ESPERA_SIN_RESPUESTA", 5.0)
    a = Abuelitos()

    async def caso():
        import time
        inicio = time.monotonic()
        a.oido.ultima_voz = inicio + 0.01   # habló después de empezar la frase
        a.oido.hablando = False
        t0 = time.monotonic()
        await a._esperar_turno(inicio, inicio)
        return time.monotonic() - t0

    dur = asyncio.run(caso())
    assert 0.15 < dur < 1.0


def test_guion_termina_antes_de_59_s(monkeypatch):
    """Sin que nadie hable, la risa final termina antes del tiempo que queda."""
    import time as _t
    reloj = {"t": 1000.0}
    monkeypatch.setattr(abuelos.time, "monotonic", lambda: reloj["t"])

    async def dormir(seg):
        reloj["t"] += max(seg, 0.02)
    monkeypatch.setattr(abuelos.asyncio, "sleep", dormir)
    a = Abuelitos(duracion=50)
    dichos = []

    async def push(frame, direction=None):
        pass
    a.push_frame = push
    orig = a._decir

    async def decir(nombre, cortable=True):
        dichos.append(nombre)
        reloj["t"] += abuelos.duracion(nombre)
        return True
    a._decir = decir
    asyncio.run(a._guion())
    assert dichos[-1].startswith("risa-final")
    assert reloj["t"] - 1000.0 <= 50.5
