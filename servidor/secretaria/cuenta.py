"""La cuenta del cliente: aviso de entrada desde otro celular, «cerrar sesiones» y borrar todo."""

from __future__ import annotations

import asyncio
import re
from datetime import date, datetime, timedelta

from . import activacion, cobro, google_calendar, retencion
from .acceso_app import Accesos, BuscadorDeSesiones
from .libreta import LIMA, BaseNoDisponible, clave_correcta

DESPEDIDA = ("Listo, borramos su cuenta de Secretaria VIP: sus datos, recados, citas, llamadas y mensajes de voz. "
             "Solo guardamos el registro de sus pagos, sin su nombre, porque la ley nos lo pide.\n\n"
             "⚠️ Falta un paso suyo: quite el desvío de llamadas marcando ##004# y el botón de llamar.")

_CERRAR = re.compile(r"(cerrar|cierra|cierre) (todas )?(mis |las )?sesiones[.!]*|"
                     r"(perd[ií]|me robaron) (el |mi )?(celular|tel[eé]fono)[.!]*", re.I)


def texto_entrada(equipo: str) -> str:
    # Solo letras y números: el nombre del equipo lo manda la app y no debe colar enlaces en el mensaje.
    limpio = " ".join(re.sub(r"[^\w\s-]", " ", equipo or "").split())[:40]
    return (f"🔐 Se abrió su app de Secretaria VIP en {limpio or 'un celular'}. Si fue usted, no haga nada. "
            "Si NO fue usted, respóndame «cerrar sesiones».")


def pide_cerrar(texto: str) -> bool:
    return bool(_CERRAR.fullmatch(" ".join((texto or "").split())))


_CLAVE = re.compile(r"mi clave(?: es)?\s*[:=]?\s+(.+)", re.I)


def poner_clave(ficha, texto: str) -> str:
    """«mi clave: girasol azul» por WhatsApp (ahí el número sí es suyo). '' si no es esta orden."""
    m = _CLAVE.fullmatch(" ".join((texto or "").split()))
    if not m:
        return ""
    clave = m[1].strip(" .!«»\"'")
    if not re.fullmatch(r"[\w\s]{5,40}", clave) or not clave_correcta(clave, clave):
        return "Su clave debe tener entre 5 y 40 letras o números. Por ejemplo: «mi clave: girasol azul»."
    ficha.clave_jefe = clave
    return ("🔑 Listo, guardé su clave. Se la pediré cuando me llame, porque el número de quien llama se puede "
            "falsificar. No se la dé a nadie y borre este mensaje.")


async def cerrar_sesiones(lib, accesos: Accesos | None, ficha) -> str:
    """Celular perdido: nadie sigue dentro de la app ni leyendo su calendario por el enlace anterior."""
    await BuscadorDeSesiones(accesos or Accesos(), lib).cerrar_todas(ficha.cliente_id)
    ficha.calendario_version += 1
    await lib.guardar_ficha(ficha)
    return ("🔒 Listo. Cerré su app en todos los celulares; para volver a entrar se pide un código nuevo. También anulé "
            "el enlace de su calendario: si lo usa, escríbame «calendario» y le mando el nuevo.")


async def borrar(lib, accesos: Accesos, estado: dict, cliente_id: str, ahora: datetime | None = None) -> float:
    """Borra TODO lo del cliente. Si algo falla lanza el error y la cuenta sigue, para poder reintentar.
    Devuelve cuánto dinero hay que devolverle: eso queda anotado aparte, con su celular, hasta que se le yapee."""
    ahora = ahora or datetime.now(LIMA)
    async with estado.setdefault("candado_pagos", asyncio.Lock()):    # que no entre un pago a medio borrar
        ficha = await lib.ficha(cliente_id)
        debe = 0.0
        if ficha:
            if activacion.por_devolver(ficha, ahora):    # está en sus 7 días: primero se desafilia
                await activacion.desafiliar(lib, estado["avisos"], ficha, ahora, "borró su cuenta", por_chat=True)
                ficha = await lib.ficha(cliente_id)
                if not ficha or not activacion.devolucion_pendiente(ficha):
                    raise BaseNoDisponible("no quedó anotada la devolución")
            debe = activacion.devolucion_pendiente(ficha)
        retencion.borrar_audios_de(cliente_id)
        await lib.borrar_cliente(cliente_id)
    accesos.cerrar_todas(cliente_id)
    for guardado in ("_falta_apellido", "_ultima_orden", "_documentos"):   # lo que quedó a medias en memoria
        estado.get(guardado, {}).pop(cliente_id, None)
    if ficha and ficha.google_token:
        await google_calendar.revocar(ficha)
    return debe


def despedida(debe: float = 0.0) -> str:
    return DESPEDIDA + (f"\n\n💸 Le devolveremos {activacion._soles(debe)}{cobro.AVISO_DEVOLUCION} por Yape a este "
                        "celular. Guardamos su número solo hasta hacerlo." if debe else "")


# ---------- quien ya no tiene servicio: a los 30 días se borra solo ----------
DIAS_SIN_SERVICIO = 30
DIAS_DE_AVISO = 7


def sin_servicio(ficha, ahora: datetime) -> bool:
    """No atiende llamadas y no hay dinero de por medio (ni pago por activar ni devolución por hacer)."""
    if ficha.por_activar or activacion.devolucion_pendiente(ficha):
        return False
    fin = cobro.fin_prueba(ficha)
    return activacion.por_pagar(ficha) or cobro.vencido(ficha, ahora.date()) or bool(fin and ahora.date() > fin)


async def borrar_abandonadas(lib, accesos: Accesos, estado: dict, ahora: datetime) -> int:
    """Una vez al día. Primero avisa y recién 7 días después borra: nunca borra a quien no se le avisó."""
    borradas, hoy = 0, ahora.date()
    for f in await lib.todas_las_fichas():
        if not sin_servicio(f, ahora):
            if f.sin_servicio_desde or f.borrado_avisado:      # volvió: la cuenta empieza de cero
                f.sin_servicio_desde = f.borrado_avisado = ""
                await lib.guardar_ficha(f)
            continue
        if not f.sin_servicio_desde:
            f.sin_servicio_desde = hoy.isoformat()
            await lib.guardar_ficha(f)
            continue
        dias = (hoy - date.fromisoformat(f.sin_servicio_desde)).days
        if not f.borrado_avisado:
            if dias < DIAS_SIN_SERVICIO - 1 - DIAS_DE_AVISO:
                continue
            f.borrado_avisado = hoy.isoformat()
            await lib.guardar_ficha(f)
            await estado["avisos"].enviar("secretaria_por_borrar", {
                "cliente_id": f.cliente_id, "celular": f.movil, "texto": (
                    f"🗂️ {cobro.trato_tarjeta(f)}, su Secretaria VIP ya no está activa. Por su privacidad, el "
                    f"{(hoy + timedelta(days=DIAS_DE_AVISO)).strftime('%d/%m')} borraremos sus datos, recados, citas y "
                    "llamadas. Si quiere conservarlos, escríbame «pagar».")})
        elif (hoy - date.fromisoformat(f.borrado_avisado)).days >= DIAS_DE_AVISO:
            await borrar(lib, accesos, estado, f.cliente_id, ahora)
            borradas += 1
    return borradas
