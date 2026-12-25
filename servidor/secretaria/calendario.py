"""Calendario de la secretaria (Héctor 15-dic 22:53: «todo eso se guarda en calendario»).

Un enlace .ics por cliente (con clave propia) que se agrega UNA vez a Google Calendar («Otros calendarios →
Desde URL») o al calendario del iPhone/Android. Trae citas y reuniones, compromisos y llamadas pendientes,
pagos de cada mes (se repiten solos, aviso un día antes) y cumpleaños (cada año). No pide la clave de Google
del cliente: es solo lectura. Google lo refresca cada varias horas; lo urgente igual llega por WhatsApp.
"""
from __future__ import annotations

import hashlib
import hmac
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

from .modelos import Ficha


def clave(cliente_id: str, secreto: str, version: int = 0) -> str:
    """version sube cuando el cliente pide «cerrar sesiones»: así un enlace que se filtró deja de servir."""
    dato = f"cal:{cliente_id}" + (f":{version}" if version else "")
    return hmac.new((secreto or "sin-clave").encode(), dato.encode(), hashlib.sha256).hexdigest()[:24]


def enlace(base: str, cliente_id: str, secreto: str, version: int = 0) -> str:
    return f"{base.rstrip('/')}/secretaria/calendario/{cliente_id}.ics?k={clave(cliente_id, secreto, version)}"


def _esc(t: str) -> str:
    return (t or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _utc(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _evento(uid: str, resumen: str, inicio: str, fin: str = "", rrule: str = "", alarma: str = "",
            descripcion: str = "") -> list[str]:
    e = ["BEGIN:VEVENT", f"UID:{uid}@secretaria-vip", f"DTSTAMP:{_utc(datetime.now(timezone.utc))}", inicio]
    e += [fin] if fin else []
    e += [f"SUMMARY:{_esc(resumen)}"] + ([f"DESCRIPTION:{_esc(descripcion)}"] if descripcion else [])
    e += [f"RRULE:{rrule}"] if rrule else []
    if alarma:
        e += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_esc(resumen)}", f"TRIGGER:{alarma}", "END:VALARM"]
    return e + ["END:VEVENT"]


def armar(f: Ficha, citas: list, tareas: list, hoy: date) -> str:
    from .modelos import una_cita
    cual = una_cita(f).split()[1].capitalize()
    lineas = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Secretaria VIP//ES", "CALSCALE:GREGORIAN",
              "METHOD:PUBLISH", f"X-WR-CALNAME:{_esc('Mi Secretaria — ' + (f.nombre or f.negocio))}",
              "X-WR-TIMEZONE:America/Lima", "REFRESH-INTERVAL;VALUE=DURATION:PT1H"]
    pendientes = {p.get("cita_id") for p in f.por_confirmar}
    for c in citas:
        nota = " (por confirmar)" if c.id in pendientes else ""
        lineas += _evento(f"cita-{c.id}", f"{cual}: {c.nombre}{nota}", f"DTSTART:{_utc(c.inicio)}",
                          f"DTEND:{_utc(c.fin)}", alarma="-PT1H", descripcion=" · ".join(x for x in (c.motivo, c.telefono) if x))
    for t in tareas:
        if t.texto.startswith("💊"):   # receta = dato de salud (Ley 29733): Google no ve el detalle (documentos.py)
            t = replace(t, texto="💊 Control médico (detalle en su WhatsApp)" if t.tipo == "ir"
                        else "💊 Medicamentos (detalle en su WhatsApp)", lugar="")
        if t.hora:
            h, m = (int(x) for x in t.hora.split(":"))
            ini = datetime(t.fecha.year, t.fecha.month, t.fecha.day, h, m, tzinfo=timezone(timedelta(hours=-5)))
            antes = "-PT10M" if t.tipo == "llamar" else "-PT1H"
            lineas += _evento(f"tarea-{t.id}", t.texto, f"DTSTART:{_utc(ini)}", f"DTEND:{_utc(ini + timedelta(minutes=30))}",
                              alarma=antes)
        else:
            lineas += _evento(f"tarea-{t.id}", t.texto, f"DTSTART;VALUE=DATE:{t.fecha:%Y%m%d}")
    for i, p in enumerate(f.pagos_mes):
        d = int(p.get("dia", 1))
        cada, mes = int(p.get("cada", 1) or 1), int(p.get("mes", 0) or 0)
        titulo = "💳 " + p["texto"][:1].upper() + p["texto"][1:]
        if cada == 12 and mes:       # SOAT, DNI, aniversario…: una vez al año
            ini, rrule = f"DTSTART;VALUE=DATE:{hoy.year}{mes:02d}{min(d, 28):02d}", "FREQ=YEARLY"
        elif cada > 1 and mes:       # cada 3 o 6 meses
            ini = f"DTSTART;VALUE=DATE:{hoy.year}{mes:02d}{min(d, 28):02d}"
            rrule = f"FREQ=MONTHLY;INTERVAL={cada};BYMONTHDAY={d if d <= 28 else -1}"
        else:
            ini = f"DTSTART;VALUE=DATE:{hoy:%Y%m}{min(d, 28):02d}"
            rrule = f"FREQ=MONTHLY;BYMONTHDAY={d if d <= 28 else -1}"
        lineas += _evento(f"pago-{f.cliente_id}-{i}", titulo, ini, rrule=rrule,
                          alarma="" if p.get("solo") else "-P1D")
    for i, c in enumerate(f.cumpleanos):
        lineas += _evento(f"cumple-{f.cliente_id}-{i}", f"🎂 Cumpleaños de {c['nombre']}",
                          f"DTSTART;VALUE=DATE:{hoy.year}{int(c['mes']):02d}{int(c['dia']):02d}",
                          rrule="FREQ=YEARLY", alarma="-P1D")
    lineas.append("END:VCALENDAR")
    # RFC 5545: líneas de máximo 75 octetos, con CRLF
    salida = []
    for linea in lineas:
        b = linea.encode()
        while len(b) > 75:
            corte = 75
            while (b[corte] & 0xC0) == 0x80:
                corte -= 1
            salida.append(b[:corte].decode())
            b = b" " + b[corte:]
        salida.append(b.decode())
    return "\r\n".join(salida) + "\r\n"
