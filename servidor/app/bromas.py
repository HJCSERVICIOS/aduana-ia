"""Bromas a contactos: solo si el suscriptor aceptó antes la responsabilidad.

Regla de Héctor (25-dic-2026): para trolear a alguien de su lista de contactos
(esposa, novia, un amigo...), el suscriptor acepta con un botón que él responde
por la broma y por el uso de los datos de esa persona. Sin aceptación no se
trolea a ningún contacto.

- La aceptación es por persona y queda guardada con fecha, versión y texto exacto.
- Elegir a quién trolear es del plan Full: con otro plan, la aceptación no enciende la broma.
- Si el texto cambia (VERSION_TEXTO), las aceptaciones viejas dejan de valer.
- Si no se puede comprobar la aceptación (base de datos caída), NO hay broma.
- La app no manda la lista de contactos: solo avisa "esta llamada es de un
  contacto" y eso se recuerda VENTANA_CONTACTO_S segundos, en memoria.
"""

from __future__ import annotations

import time

from loguru import logger

from .almacen import normalizar
from .planes import planes

# El mismo texto y versión que muestra la app (res/values/strings.xml);
# tests/test_bromas.py revisa que sean iguales. Si cambia el texto, subir la versión.
VERSION_TEXTO = "2026-12-25"
TEXTO_ACEPTACION = (
    "Quiero que Aduana le haga una broma telefónica a esta persona de mis contactos. "
    "Acepto que yo soy el único responsable de la broma y de sus consecuencias, y que yo soy "
    "responsable de usar los datos de esa persona (su nombre, su número y la grabación de su "
    "llamada) para hacerla. No la usaré para acosar ni amenazar, y la quitaré si esa persona "
    "me lo pide."
)

# Un contacto que no contesta se desvía a la Aduana a los 20-30 s de timbrar.
VENTANA_CONTACTO_S = 120.0


async def broma_permitida(almacen, usuario_id: str, numero: str) -> bool:
    """True solo si hay una aceptación vigente de ESTE usuario para ESTE número."""
    if almacen is None or not numero:
        return False
    try:
        return await almacen.broma_aceptada(usuario_id, numero, VERSION_TEXTO)
    except Exception as e:
        logger.warning(f"No se pudo comprobar la aceptación de broma para {numero}: no se trolea ({e})")
        return False


class ContactosLlamando:
    """Llamadas que la app marcó como «es un contacto»."""

    def __init__(self, reloj=time.monotonic):
        self.reloj = reloj
        self._hasta: dict[tuple[str, str], float] = {}

    def avisar(self, usuario_id: str, numero: str) -> None:
        ahora = self.reloj()
        self._hasta = {k: v for k, v in self._hasta.items() if v > ahora}
        if n := normalizar(numero):
            self._hasta[(usuario_id, n)] = ahora + VENTANA_CONTACTO_S

    def es_contacto(self, usuario_id: str, numero: str) -> bool:
        return self._hasta.get((usuario_id, numero), 0) > self.reloj()


contactos_llamando = ContactosLlamando()


async def mirar_contacto(almacen, usuario_id: str, numero: str) -> tuple[bool, bool]:
    """(broma, contacto sin broma). El que tuvo una broma aceptada que su plan ya no permite
    sigue siendo un contacto: tampoco se le trolea como a un desconocido."""
    aceptada = await broma_permitida(almacen, usuario_id, numero)
    broma = aceptada and await planes.elige_numeros(usuario_id)
    return broma, not broma and (aceptada or contactos_llamando.es_contacto(usuario_id, numero))
