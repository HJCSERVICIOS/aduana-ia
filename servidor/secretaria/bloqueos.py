"""Clave del jefe por teléfono: tras varios fallos seguidos se bloquea un rato, aunque corten y vuelvan a llamar."""

from __future__ import annotations

import time

MAX_FALLOS = 6
BLOQUEO_S = 3600
TEXTO = ("🔐 Alguien llamó desde su número y falló varias veces la clave de su secretaria. Bloqueé las órdenes por "
         "teléfono durante 1 hora. Si no fue usted, cambie su clave: escríbame «mi clave: » y la nueva.")

_fallos: dict[str, list[float]] = {}


def _recientes(cliente_id: str, ahora: float) -> list[float]:
    return [t for t in _fallos.get(cliente_id, []) if ahora - t < BLOQUEO_S]


def bloqueado(cliente_id: str, ahora: float | None = None) -> bool:
    return len(_recientes(cliente_id, ahora or time.time())) >= MAX_FALLOS


def fallo(cliente_id: str, ahora: float | None = None) -> bool:
    """Anota un fallo. True solo en el que lo bloquea (para avisar una vez)."""
    ahora = ahora or time.time()
    _fallos[cliente_id] = [*_recientes(cliente_id, ahora), ahora]
    return len(_fallos[cliente_id]) == MAX_FALLOS


def acierto(cliente_id: str) -> None:
    _fallos.pop(cliente_id, None)
