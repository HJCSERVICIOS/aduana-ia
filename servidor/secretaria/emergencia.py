"""Emergencias: se AVISAN al instante, nunca se pasa la llamada (Héctor 15-dic, 16:56).

Antes la palabra "emergencia" desviaba la llamada al celular del profesional. Héctor lo cambió:
si los cobradores descubren esa brecha, todos dirán "emergencia" y el profesional contestará
creyendo que es real. Ahora:
  - Siempre está activo (no se puede apagar).
  - Solo 5 palabras graves (Héctor 16-dic): detención, accidente, hospital, ambulancia, falla en obra.
    "Emergencia" o "urgente" solos NO cuentan: es lo primero que diría un cobrador.
  - La secretaria NO pasa la llamada: le hace sonar un TIMBRE al celular del profesional y le manda
    un WhatsApp con el número, el nombre de quien llama y cuál es la emergencia. Si quiere, él la
    devuelve; si no, queda registrada (Héctor 16-dic 03:56). Fuera de la ventana de 24 h el WhatsApp
    es plantilla pagada: descuenta 40 s.

Dos seguros: sin IA (las palabras sobre la transcripción) y con IA (la secretaria tiene orden de
llamar a `emergencia` cuando lo entienda aunque no use ninguna de estas palabras).
"""

from __future__ import annotations

import re
import unicodedata

# Héctor 16-dic 03:56: SOLO palabras graves, pocas, para que los cobradores no puedan usarlas para asustar
# (se quitaron "notificación judicial", "multas", "cierre de mes", "delivery", "embargo"…). Para todos los rubros:
# detención, accidente, hospital, ambulancia y falla en obra.
GENERALES = (
    "detencion", "detenido", "detenida", "lo detuvieron", "la detuvieron", "lo han detenido", "la han detenido",
    "accidente", "accidentado", "accidentada",
    "hospital", "lo llevaron al hospital", "la llevaron al hospital", "esta en el hospital",
    "ambulancia",
    "falla en obra", "falla en la obra", "falla de la obra",
)
POR_RUBRO: dict[str, tuple[str, ...]] = {}   # ya no hay paquetes por rubro (decisión de Héctor)
# "No es una emergencia" no cuenta.
NEGACION = re.compile(r"\bno\s+(es\s+)?(una\s+|nada\s+de\s+)?(emergencia|urgencia|urgente|grave)\b")


def _limpio(texto: str) -> str:
    t = unicodedata.normalize("NFKD", (texto or "").lower())
    return " ".join("".join(c for c in t if not unicodedata.combining(c)).split())


def palabras(rubro: str = "") -> tuple[str, ...]:
    return GENERALES + POR_RUBRO.get(rubro or "", ())


def es_emergencia(texto: str, rubro: str = "") -> bool:
    t = _limpio(texto)
    if not t or NEGACION.search(t):
        return False
    return any(re.search(rf"\b{p}", t) for p in palabras(rubro))


async def alertar(libreta, avisos, f, nombre: str, numero: str, motivo: str, ahora) -> None:
    """Timbre al celular + WhatsApp con número, nombre y emergencia. Nunca se pasa la llamada."""
    from .resumen import SEGUNDOS_PLANTILLA_WHATSAPP, ventana_abierta
    await avisos.enviar("secretaria_emergencia", {"cliente_id": f.cliente_id, "celular": f.movil,
                                                  "nombre": nombre, "numero": numero, "motivo": motivo,
                                                  "timbrar": True})
    if libreta is not None and ahora is not None and not ventana_abierta(f, ahora):
        from .minutos import cobrar_lectura
        await cobrar_lectura(libreta, f, motivo, ahora, "aviso de emergencia (mensaje pagado de WhatsApp)",
                             SEGUNDOS_PLANTILLA_WHATSAPP)
