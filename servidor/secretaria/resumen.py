"""Resumen diario y agenda de la mañana, por WhatsApp.

- hora_agenda (07:30): citas de hoy, llamadas que el jefe debe hacer hoy, recados pendientes.
- hora_resumen (20:00): quién llamó, a qué hora, qué pasó; citas y pendientes de mañana.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta

from loguru import logger

from .agenda import decir_dia
from .libreta import LIMA
from .modelos import Ficha

ICONO = {"directo": "📲", "secretaria": "🗣️", "buzon": "📼", "jefe": "👔", "spam": "🚫"}


def _hora(t: datetime) -> str:
    return t.astimezone(LIMA).strftime("%H:%M")


async def _citas_del_dia(libreta, ficha: Ficha, d: date):
    inicio = datetime.combine(d, datetime.min.time(), LIMA)
    return sorted(await libreta.citas_entre(ficha.cliente_id, inicio, inicio + timedelta(days=1)),
                  key=lambda c: c.inicio)


async def agenda_de_hoy(libreta, ficha: Ficha, hoy: date) -> str:
    citas = await _citas_del_dia(libreta, ficha, hoy)
    tareas = await libreta.tareas_entre(ficha.cliente_id, hoy - timedelta(days=7), hoy)
    recados = await libreta.recados(ficha.cliente_id)
    if not (citas or tareas):
        return f"☀️ Buenos días. Hoy {decir_dia(hoy)} no tienes citas ni llamadas pendientes."
    lineas = [f"☀️ Buenos días. Tu agenda de hoy {decir_dia(hoy)}:"]
    lineas += [f"🗓️ {_hora(c.inicio)} {c.nombre}" + (f" — {c.motivo}" if c.motivo else "") for c in citas]
    lineas += [("⏰ " if t.fecha == hoy else "⏰ (atrasada) ") + t.texto for t in tareas]
    if recados:
        lineas.append(f"📝 {len(recados)} recado(s) esperando que llamen.")
    return "\n".join(lineas)


async def resumen_del_dia(libreta, ficha: Ficha, hoy: date) -> str:
    llamadas = await libreta.llamadas_del_dia(ficha.cliente_id, hoy)
    spam = [x for x in llamadas if x.accion == "spam"]
    reales = [x for x in llamadas if x.accion != "spam"]
    lineas = [f"📋 Resumen de hoy {decir_dia(hoy)}: {len(reales)} llamada(s)"
              + (f" y {len(spam)} robot(s)/spam colgados por el portero" if spam else "") + "."]
    for x in reales:
        # Todo sale a nombre propio; el número solo si la persona no dijo su nombre.
        quien = x.nombre or (f"{x.numero} (no dijo su nombre)" if x.numero else "número oculto")
        lineas.append(f"{ICONO.get(x.accion, '•')} {_hora(x.hora)} {quien}" + (" ❗URGENTE" if x.urgente else "")
                      + (f" — {x.detalle}" if x.detalle else ""))
    manana = hoy + timedelta(days=1)
    citas = await _citas_del_dia(libreta, ficha, manana)
    tareas = await libreta.tareas_entre(ficha.cliente_id, manana, manana)
    if citas or tareas:
        lineas.append(f"\nMañana {decir_dia(manana)}:")
        lineas += [f"🗓️ {_hora(c.inicio)} {c.nombre}" for c in citas]
        lineas += [f"⏰ {t.texto}" for t in tareas]
    pend = await libreta.recados(ficha.cliente_id)
    if pend:
        lineas.append("\n📝 Recados sin entregar: " + "; ".join(r.para_nombre for r in pend))
    return "\n".join(lineas)


async def revisar(libreta, avisos, ahora: datetime, enviados: set) -> None:
    """Manda la agenda o el resumen a quien le toque en este minuto (una sola vez por día)."""
    hhmm = ahora.strftime("%H:%M")
    for f in await libreta.todas_las_fichas():
        for clase, hora, armar in (("agenda", f.hora_agenda, agenda_de_hoy),
                                   ("resumen", f.hora_resumen, resumen_del_dia)):
            clave = (f.cliente_id, clase, ahora.date())
            if hora == hhmm and clave not in enviados:
                enviados.add(clave)
                texto = await armar(libreta, f, ahora.date())
                await avisos.enviar(f"secretaria_{clase}", {"cliente_id": f.cliente_id, "texto": texto})


async def programador(libreta, avisos):
    """Revisa cada minuto si a algún cliente le toca su agenda o su resumen."""
    enviados: set[tuple[str, str, date]] = set()
    while True:
        try:
            await revisar(libreta, avisos, datetime.now(LIMA), enviados)
        except Exception as e:
            logger.exception(f"Secretaria: falló el resumen programado: {e}")
        await asyncio.sleep(60 - datetime.now(LIMA).second)
