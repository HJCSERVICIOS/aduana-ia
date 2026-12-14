"""Horario prohibido para cobranza en Perú (art. 62, Ley 29571).

Prohibido: entre las 20:00 y las 07:00, sábados, domingos y feriados.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

LIMA = ZoneInfo("America/Lima")

# Feriados nacionales de fecha fija (mes, día). Revisar cada año por cambios.
FERIADOS_FIJOS = {
    (1, 1), (5, 1), (6, 7), (6, 29), (7, 23), (7, 28), (7, 29),
    (8, 6), (8, 30), (10, 8), (11, 1), (12, 8), (12, 9), (12, 25),
}


def _pascua(anio: int) -> date:
    """Domingo de Pascua (algoritmo de Meeus/Butcher)."""
    a = anio % 19
    b, c = divmod(anio, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = ((h + l - 7 * m + 114) % 31) + 1
    return date(anio, mes, dia)


def es_feriado(d: date) -> bool:
    if (d.month, d.day) in FERIADOS_FIJOS:
        return True
    pascua = _pascua(d.year)
    return d in (pascua - timedelta(days=3), pascua - timedelta(days=2))  # Jueves y Viernes Santo


def horario_prohibido(momento: datetime | None = None) -> bool:
    ahora = (momento or datetime.now(LIMA)).astimezone(LIMA)
    if ahora.weekday() >= 5 or es_feriado(ahora.date()):
        return True
    return ahora.hour >= 20 or ahora.hour < 7
