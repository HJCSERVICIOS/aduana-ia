"""Cambios al instante por WhatsApp o por voz (Héctor 16-dic 04:08: «usted tiene el control total»).

  «Cambia la regla de los bancos»            → le vuelve a hacer esa pregunta y guarda lo que conteste
  «Cambia la regla de los bancos: córtalos»  → lo cambia de una
  «Borra el recordatorio del gimnasio»       → lo quita (y no se lo vuelve a preguntar)
  «Estoy de vacaciones (hasta el 5 de enero)» / «ya volví» → todos al buzón, menos emergencias
  «Cambia mi horario: de 9 a 7»

Sin IA (velocidad). Devuelve la respuesta de la secretaria o None si el texto no era un cambio.
"""

from __future__ import annotations

import re
from datetime import date

from . import configuracion, recordatorios
from .modelos import Ficha

_TEMAS: tuple[tuple[str, str], ...] = (
    (r"horario|hora de atencion", "horario"),
    (r"banco|financier", "bancos"),
    (r"seguro", "seguros"),
    (r"empresa|proveedor|laboratorio|visitador|contratista", "empresas"),
    (r"\bbots?\b|robot|spam|cobranza|call center|ventas|filtro", "filtro"),
    (r"agenda (del dia|de la manana|diaria)|agenda de las", "agenda_manana"),
    (r"resumen", "resumen_noche"),
    (r"recordatorios? de (mis )?llamadas|avisos? antes|aviso de (mis )?llamadas", "recordatorios"),
    (r"\bfotos?\b|documentos?|recetas?|facturas?|recibos?|citacion", "leer_documentos"),
    (r"\bcitas?\b|reunion|sesion|agenda", "citas"),
    (r"recado", "recados"),
    (r"audio|al instante|aviso inmediato|avisos inmediatos", "aviso_inmediato"),
    (r"respuesta|responder|confirmacion", "responder_al_toque"),
    (r"mensajes|amigos|personales|pichanga|voley", "enviar_mensajes"),
)

_CAMBIA = re.compile(r"^(?:por favor\s+)?(?:cambia|cambiar|cambiame|modifica|modificar|ajusta|ajustar|configura)\s+"
                     r"(?:la regla|la configuracion|la funcion|el modo|lo|mi|mis|el|la|los|las)?\s*(?:de\s+|del\s+)?"
                     r"(?:los\s+|las\s+|la\s+|el\s+|mi\s+|mis\s+)?(.+)$")
_BORRA = re.compile(r"^(?:por favor\s+)?(?:borra|borrar|borrame|elimina|eliminar|quita|quitar|quitame|cancela|"
                    r"ya no me recuerdes)\s+(.+)$")
_VACACIONES = re.compile(r"\b(estoy|me voy|salgo|me fui) de vacaciones\b")
_VOLVI = re.compile(r"\b(ya )?(volvi|regrese|termin(aron|o) (mis|las) vacaciones|se acabaron (mis|las) vacaciones|"
                    r"fin de (mis )?vacaciones)\b")


def _ll(t: str) -> str:
    return configuracion._ll(" ".join((t or "").split())).strip(" .!¡¿?")


def _tema(t: str) -> str:
    return next((clave for patron, clave in _TEMAS if re.search(patron, t)), "")


def _confirmacion(ficha: Ficha, clave: str, dicho: str) -> str:
    h = configuracion.POR_CLAVE[clave]
    return f"✅ Listo, actualizado al instante. {dicho}\n{'✅' if ficha.activa(clave) else '❌'} " \
           f"{configuracion.corto(h, ficha)}"


def responder(ficha: Ficha, texto: str, hoy: date) -> str | None:
    t = _ll(texto)
    if not t:
        return None
    # ¿Contesta a «cambia la regla de…» que se le preguntó antes?
    if ficha.cambio_pendiente:
        clave, ficha.cambio_pendiente = ficha.cambio_pendiente, ""
        dicho = configuracion.responder(ficha, clave, texto)
        if dicho:
            return _confirmacion(ficha, clave, dicho)
    if _VOLVI.search(t) and ficha.vacaciones_hasta:
        ficha.vacaciones_hasta = ""
        return "¡Bienvenido de vuelta! Desde ahora atiendo sus llamadas otra vez." if ficha.genero != "f" else \
            "¡Bienvenida de vuelta! Desde ahora atiendo sus llamadas otra vez."
    if _VACACIONES.search(t):
        fecha = recordatorios._fecha(t.split("hasta", 1)[1]) if "hasta" in t else None
        if fecha and fecha[1]:
            anio = hoy.year + (1 if (fecha[1], fecha[0]) < (hoy.month, hoy.day) else 0)
            try:
                ficha.vacaciones_hasta = date(anio, fecha[1], fecha[0]).isoformat()
            except ValueError:
                ficha.vacaciones_hasta = "si"
        else:
            ficha.vacaciones_hasta = "si"
        hasta = "" if ficha.vacaciones_hasta == "si" else \
            f" hasta el {int(ficha.vacaciones_hasta[8:])}/{int(ficha.vacaciones_hasta[5:7])}"
        return (f"🌴 ¡Que descanse! Mientras esté de vacaciones{hasta}, mando a todos al buzón de voz con un mensaje "
                "de que no está disponible; tomo los recados y se los agendo. Las emergencias le llegan igual. "
                + ("Vuelvo a atender sola ese día." if hasta else "Cuando regrese, escríbame «ya volví»."))
    m = _BORRA.match(t)
    if m and not re.search(r"\brecados?\b|\bcita\b|\breunion\b|\bpendiente|\baviso\b", m.group(1)):
        return _borrar(ficha, m.group(1))
    m = _CAMBIA.match(t)
    if m:
        resto = m.group(1)
        clave = _tema(resto.split(":")[0].split(",")[0]) or _tema(resto)
        if not clave:
            return None
        partes = re.split(r"[:,]|\bque\b|\bponla\b|\bponlo\b|\ba\b(?=\s+(las|\d))", resto, maxsplit=1)
        instruccion = partes[-1] if len(partes) > 1 else ""
        if clave == "horario":
            instruccion = resto
        if instruccion:
            dicho = configuracion.responder(ficha, clave, instruccion)
            if dicho:
                return _confirmacion(ficha, clave, dicho)
        ficha.cambio_pendiente = clave
        return "Claro. " + configuracion.oferta(configuracion.POR_CLAVE[clave], ficha)
    return None


def _borrar(ficha: Ficha, que: str) -> str | None:
    dijo_recordatorio = bool(re.search(r"recordatorio|aviso|pago|cumple", que))
    que = re.sub(r"^(el |la |los |las )?(recordatorios?|avisos?|pagos?)\s+(de |del |de la |de los |de las )?", "", que)
    if not que:
        return None
    quitados = []
    quedan = []
    for p in ficha.pagos_mes:
        item = recordatorios.POR_CLAVE.get(p.get("clave", ""))
        palabras = [w for w in _ll(p.get("texto", "")).split() if len(w) > 3]
        if (item and re.search(item.patron, que)) or any(w in que for w in palabras):
            quitados.append(item.nombre if item else p.get("texto", ""))
            if item and item.clave not in ficha.recordatorios_no_aplica:
                ficha.recordatorios_no_aplica.append(item.clave)
        else:
            quedan.append(p)
    ficha.pagos_mes = quedan
    if re.search(r"cumple", que) or not quitados:
        resto = []
        for c in ficha.cumpleanos:
            nombre = _ll(c.get("nombre", ""))
            if nombre and (nombre in que or any(w in que for w in nombre.split() if len(w) > 2)):
                quitados.append(f"el cumpleaños de {c.get('nombre')}")
            else:
                resto.append(c)
        ficha.cumpleanos = resto
    if quitados:
        return "🗑️ Listo, borré: " + ", ".join(quitados) + ". No se lo vuelvo a recordar."
    lista = [p.get("texto", "") for p in ficha.pagos_mes] + [f"cumpleaños de {c.get('nombre')}" for c in ficha.cumpleanos]
    if not dijo_recordatorio:
        return None
    return "No encontré ese recordatorio." + (" Tengo: " + "; ".join(lista[:12]) + "." if lista else "")
