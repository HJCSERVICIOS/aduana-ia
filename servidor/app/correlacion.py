"""¿De qué suscriptor es esta llamada desviada?

Número compartido: muchas personas desvían a un mismo número de la Aduana.
Para saber a quién iba la llamada hay dos caminos:

1. Cabecera de desvío (Diversion o History-Info) que pone el proveedor del
   número SIP. Si llega, manda.
2. Plan B: la app del celular avisa "rechacé el número X a la hora T" y el
   servidor cruza número y hora con la llamada que entra.

Si nada cuadra con seguridad (dos clientes a la vez, aviso que no llega), se devuelve
None: esa llamada no es de nadie y no se le pasa a ningún cliente.

El aviso del Plan B sirve una sola vez, pero la central pregunta varias veces por la misma
llamada (saludo, aviso, portero, bot, transferencia). Por eso la respuesta se recuerda con
el id que Asterisk le da a la llamada: `de_llamada()`.
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass

from .almacen import normalizar

# Un aviso vale por este tiempo (el desvío del operador tarda unos segundos).
VENTANA_S = 20.0
# Cuánto se recuerda de quién es una llamada (la transferida puede durar).
MEMORIA_LLAMADA_S = 4 * 3600.0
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
    metodo: str  # "cabecera" | "plan_b" | "plan_b_oculto" | "unico" | "empate" | "ajeno" | "sin_dato"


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
        # id de la llamada en Asterisk → (de quién es, cuándo se supo)
        self._llamadas: dict[str, tuple[Resultado, float]] = {}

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
        numero = normalizar(numero_entrante)
        desviados = [t for t in map(numero_de_cabecera, (diversion, history)) if t]
        for tel in desviados:
            if tel in self.telefonos:
                usuario = self.telefonos[tel]
                # Su aviso ya no hace falta: si quedara, podría pegarse a la llamada de otro cliente.
                self._avisos = [a for a in self._avisos if (a.usuario_id, a.numero) != (usuario, numero)]
                return Resultado(usuario, "cabecera")

        self._limpiar()
        candidatos = [a for a in self._avisos if a.numero == numero]
        if not candidatos:
            # "ajeno": la desvió un celular que no es de ningún cliente (nunca lo fue o cambió de número).
            return Resultado(None, "ajeno" if desviados else "sin_dato")
        if len({a.usuario_id for a in candidatos}) > 1:
            # El mismo número llamó a dos clientes en 20 s (casi siempre un call center). No se adivina:
            # el desvío de uno puede demorar más que el del otro y la llamada iría al cliente equivocado.
            return Resultado(None, "empate")
        elegido = min(candidatos, key=lambda a: a.hora)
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

    # ---------- una respuesta por llamada ----------
    def recordar(self, llamada: str, r: Resultado) -> None:
        if not llamada:
            return
        ahora = self.reloj()
        self._llamadas = {k: v for k, v in self._llamadas.items() if ahora - v[1] < MEMORIA_LLAMADA_S}
        self._llamadas[llamada] = (r, ahora)

    def recordada(self, llamada: str) -> Resultado | None:
        r = self._llamadas.get(llamada)
        return r[0] if r else None

    async def de_llamada(self, llamada: str, numero_entrante: str, diversion: str = "", history: str = "") -> Resultado:
        """Como resolver(), pero todas las preguntas sobre la misma llamada dan el mismo cliente."""
        previa = self.recordada(llamada)
        if previa and previa.metodo != "sin_dato":
            return previa
        # Si ya se esperó el aviso una vez, se mira de nuevo por si llegó tarde, sin volver a esperar.
        r = await self.resolver(numero_entrante, diversion, history, espera_s=0 if previa else ESPERA_AVISO_S)
        self.recordar(llamada, r)
        return r


correlador = Correlador()
