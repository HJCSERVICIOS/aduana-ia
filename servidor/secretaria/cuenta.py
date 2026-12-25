"""La cuenta del cliente: aviso de entrada desde otro celular, «cerrar sesiones» y borrar todo."""

from __future__ import annotations

import re

from . import google_calendar, retencion
from .acceso_app import Accesos, BuscadorDeSesiones
from .libreta import clave_correcta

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


async def borrar(lib, accesos: Accesos, estado: dict, cliente_id: str) -> None:
    """Borra TODO lo del cliente. Si algo falla lanza el error y la cuenta sigue, para poder reintentar."""
    ficha = await lib.ficha(cliente_id)
    retencion.borrar_audios_de(cliente_id)
    await lib.borrar_cliente(cliente_id)
    accesos.cerrar_todas(cliente_id)
    for guardado in ("_falta_apellido", "_ultima_orden", "_documentos"):   # lo que quedó a medias en memoria
        estado.get(guardado, {}).pop(cliente_id, None)
    if ficha and ficha.google_token:
        await google_calendar.revocar(ficha)
