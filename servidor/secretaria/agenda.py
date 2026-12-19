"""Agenda: horarios libres y reserva de citas.

La secretaria solo ofrece horas dentro del horario de la ficha y que no choquen
con citas ya tomadas NI con lo que el profesional tiene ocupado en su Google Calendar
(si lo conectó: google_calendar.py). Cada cita reservada se copia a su Google Calendar.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import google_calendar
from .modelos import Cita, Ficha

LIMA = ZoneInfo("America/Lima")
ANTICIPACION_MIN = timedelta(hours=1)  # no se ofrece una cita para dentro de 10 minutos
DIAS_ES = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


def huecos_del_dia(ficha: Ficha, dia: date, ocupadas: list[Cita], ahora: datetime) -> list[datetime]:
    paso = timedelta(minutes=ficha.minutos_por_cita)
    libres = []
    for tramo in ficha.tramos(dia.weekday()):
        t = datetime.combine(dia, tramo.desde, LIMA)
        fin_tramo = datetime.combine(dia, tramo.hasta, LIMA)
        while t + paso <= fin_tramo:
            choca = any(c.inicio < t + paso and c.fin > t for c in ocupadas)
            if not choca and t >= ahora + ANTICIPACION_MIN:
                libres.append(t)
            t += paso
    return libres


async def horarios_libres(libreta, ficha: Ficha, desde: datetime, dias: int = 7, maximo: int = 6) -> list[datetime]:
    """Las primeras `maximo` horas libres en los próximos `dias` días."""
    inicio = datetime.combine(desde.date(), datetime.min.time(), LIMA)
    ocupadas = await libreta.citas_entre(ficha.cliente_id, inicio, inicio + timedelta(days=dias))
    ocupadas += await google_calendar.ocupado(ficha, inicio, inicio + timedelta(days=dias))
    libres: list[datetime] = []
    for i in range(dias):
        libres += huecos_del_dia(ficha, (inicio + timedelta(days=i)).date(), ocupadas, desde)
        if len(libres) >= maximo:
            break
    return libres[:maximo]


async def reservar(libreta, ficha: Ficha, inicio: datetime, nombre: str, telefono: str = "",
                   motivo: str = "", ahora: datetime | None = None, por_confirmar: bool = False) -> Cita | None:
    """Reserva si la hora sigue libre (también en su Google Calendar). None si ya no está disponible."""
    ahora = ahora or datetime.now(LIMA)
    inicio = inicio if inicio.tzinfo else inicio.replace(tzinfo=LIMA)
    ocupadas = await libreta.citas_entre(ficha.cliente_id, inicio - timedelta(days=1), inicio + timedelta(days=1))
    ocupadas += await google_calendar.ocupado(ficha, inicio - timedelta(hours=2), inicio + timedelta(hours=2))
    if inicio not in huecos_del_dia(ficha, inicio.date(), ocupadas, ahora):
        return None
    cita = Cita(ficha.cliente_id, inicio, inicio + timedelta(minutes=ficha.minutos_por_cita),
                nombre=nombre, telefono=telefono, motivo=motivo)
    cita = await libreta.guardar_cita(cita)
    await google_calendar.poner_cita(ficha, cita, por_confirmar)
    return cita


def decir_reloj(t: datetime) -> str:
    """'3:30 de la tarde', '1 de la tarde', '9 de la mañana'."""
    h = t.hour % 12 or 12
    parte = ("de la mañana" if t.hour < 12 else "del mediodía" if t.hour == 12
             else "de la tarde" if t.hour < 19 else "de la noche")
    minutos = f":{t.minute:02d}" if t.minute else ""
    return f"{h}{minutos} {parte}"


def a_las(t: datetime) -> str:
    """'a la 1 de la tarde', 'a las 3:30 de la tarde'."""
    return ("a la " if t.hour % 12 == 1 else "a las ") + decir_reloj(t)


def decir_hora(t: datetime) -> str:
    """Como lo diría una secretaria: 'martes 16 a las 3:30 de la tarde'."""
    return f"{DIAS_ES[t.weekday()]} {t.day} {a_las(t)}"


MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre")


def decir_dia(d: date) -> str:
    """'viernes 18 de diciembre'."""
    return f"{DIAS_ES[d.weekday()]} {d.day} de {MESES[d.month - 1]}"
