"""¿De qué suscriptor es esta llamada desviada?

Número compartido: muchas personas desvían a un mismo número de la Aduana.
Para saber a quién iba la llamada hay dos caminos:

1. Cabecera de desvío (Diversion o History-Info) que pone el proveedor del
   número SIP. Si llega, manda.
2. Plan B: la app del celular avisa "rechacé el número X a la hora T" y el
   servidor cruza número y hora con la llamada que entra.

Si nada cuadra con seguridad (empate, aviso que no llega), se devuelve None y
atiende el portero genérico, sin datos de ningún usuario.
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass

from .almacen import normalizar

# Un aviso vale por este tiempo (el desvío del operador tarda unos segundos).
VENTANA_S = 20.0
# Dos avisos más cercanos que esto se consideran empate.
EMPATE_S = 1.0
# Cuánto se espera un aviso que todavía no llega.
ESPERA_AVISO_S = 1.5


@dataclass
class Aviso:
    usuario_id: str
    numero: str  # normalizado; "" si era oculto
    hora: float  # time.monotonic() del servidor al recibirlo


@dataclass
class Resultado:
    usuario_id: str | None
    metodo: str  # "cabecera" | "plan_b" | "plan_b_oculto" | "empate" | "sin_dato"


_NUMERO_EN_CABECERA = re.compile(r"<?(?:sips?|tel):\+?([0-9]{6,15})")


def numero_de_cabecera(valor: str) -> str:
    """Saca el número desviado de una cabecera Diversion o History-Info.

    History-Info trae varias entradas; la primera es el número marcado
    originalmente (el del suscriptor).
    """
    if not valor:
        return ""
    m = _NUMERO_EN_CABECERA.search(valor)
    return normalizar(m.group(1)) if m else ""


class Correlador:
    def __init__(self, telefonos: dict[str, str] | None = None, reloj=time.monotonic):
        # teléfono normalizado del suscriptor → usuario_id
        self.telefonos = dict(telefonos or {})
        self.reloj = reloj
        self._avisos: list[Aviso] = []
        # Una espera por llamada que aguarda un aviso; se crean dentro del loop que espera.
        self._esperas: set[asyncio.Event] = set()

    # ---------- avisos de la app ----------
    def registrar_rechazo(self, usuario_id: str, numero: str) -> None:
        self._limpiar()
        self._avisos.append(Aviso(usuario_id, normalizar(numero), self.reloj()))
        for e in list(self._esperas):
            e.set()

    def _limpiar(self) -> None:
        limite = self.reloj() - VENTANA_S
        self._avisos = [a for a in self._avisos if a.hora >= limite]

    # ---------- resolver ----------
    def resolver_ya(self, numero_entrante: str, diversion: str = "", history: str = "") -> Resultado:
        for cab in (diversion, history):
            tel = numero_de_cabecera(cab)
            if tel and tel in self.telefonos:
                return Resultado(self.telefonos[tel], "cabecera")

        self._limpiar()
        numero = normalizar(numero_entrante)
        candidatos = [a for a in self._avisos if a.numero == numero]
        if not candidatos:
            return Resultado(None, "sin_dato")
        ahora = self.reloj()
        candidatos.sort(key=lambda a: ahora - a.hora)
        usuarios = {a.usuario_id for a in candidatos}
        if len(usuarios) > 1:
            primero, segundo = candidatos[0], next(a for a in candidatos if a.usuario_id != candidatos[0].usuario_id)
            if abs(primero.hora - segundo.hora) < EMPATE_S:
                return Resultado(None, "empate")
        elegido = candidatos[0]
        # Se consume el aviso para que no sirva para otra llamada.
        self._avisos.remove(elegido)
        return Resultado(elegido.usuario_id, "plan_b" if numero else "plan_b_oculto")

    async def resolver(self, numero_entrante: str, diversion: str = "", history: str = "",
                       espera_s: float = ESPERA_AVISO_S) -> Resultado:
        """Como resolver_ya, pero si no hay aviso espera un instante a que llegue."""
        r = self.resolver_ya(numero_entrante, diversion, history)
        if r.metodo != "sin_dato" or espera_s <= 0:
            return r
        espera = asyncio.Event()
        self._esperas.add(espera)
        try:
            await asyncio.wait_for(espera.wait(), timeout=espera_s)
        except asyncio.TimeoutError:
            return r
        finally:
            self._esperas.discard(espera)
        return self.resolver_ya(numero_entrante, diversion, history)


correlador = Correlador()
