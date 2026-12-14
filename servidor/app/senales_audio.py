"""Huella de audio: silencio del marcador predictivo al contestar.

Un humano que llama habla apenas se contesta. Un marcador automático deja
1-2 segundos de silencio mientras conecta al operador. Este procesador mide
cuánto tarda en aparecer voz en el audio entrante y, si la persona no habla,
le da la señal al bot para que salude.
"""

from __future__ import annotations

import array
import asyncio
import math
import time
from collections.abc import Awaitable, Callable

from pipecat.frames.frames import Frame, InputAudioRawFrame
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

UMBRAL_RMS = 500          # nivel de voz en PCM 16 bits; ajustar con llamadas reales
TRAMOS_CON_VOZ = 3        # tramos seguidos (~60 ms) por encima del umbral = voz
ESPERA_MAX_S = 2.5        # si nadie habla en este tiempo, el bot saluda


def rms(pcm16: bytes) -> float:
    muestras = array.array("h", pcm16[: len(pcm16) - (len(pcm16) % 2)])
    if not muestras:
        return 0.0
    return math.sqrt(sum(m * m for m in muestras) / len(muestras))


class DetectorSilencioInicial(FrameProcessor):
    def __init__(self, al_terminar: Callable[[int | None, bool], Awaitable[None]], **kwargs):
        """al_terminar(silencio_ms, hablo_primero) se llama una sola vez."""
        super().__init__(**kwargs)
        self._al_terminar = al_terminar
        self._inicio: float | None = None
        self._seguidos = 0
        self._listo = False
        self._tarea: asyncio.Task | None = None

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, InputAudioRawFrame) and not self._listo and self._inicio is not None:
            if rms(frame.audio) >= UMBRAL_RMS:
                self._seguidos += 1
                if self._seguidos >= TRAMOS_CON_VOZ:
                    await self._terminar(int((time.monotonic() - self._inicio) * 1000), True)
            else:
                self._seguidos = 0
        await self.push_frame(frame, direction)

    def iniciar(self):
        """Se llama cuando la llamada queda establecida (no al arrancar el pipeline)."""
        if self._inicio is None:
            self._inicio = time.monotonic()
            self._tarea = asyncio.create_task(self._vencimiento())

    async def _vencimiento(self):
        await asyncio.sleep(ESPERA_MAX_S)
        if not self._listo:
            await self._terminar(None, False)

    async def _terminar(self, silencio_ms: int | None, hablo_primero: bool):
        if self._listo:
            return
        self._listo = True
        if self._tarea and not self._tarea.done() and asyncio.current_task() is not self._tarea:
            self._tarea.cancel()
        await self._al_terminar(silencio_ms, hablo_primero)
