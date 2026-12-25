"""Abuelitos grabados con turnos de verdad (sin IA).

Asterisk no trae un detector de voz que diga "está hablando AHORA": su
BackgroundDetect solo avisa cuando alguien habla y luego hace una pausa, y si la
persona habla de corrido la central creía que ya se había callado. Aquí el
servidor recibe el audio de quien llama (SIP, extensión «abuelos») y mide su
volumen cada 20 ms. Reglas (Héctor, 19-dic):
- Si quien llama habla, el abuelito se calla al toque (su frase se corta).
- Los abuelitos responden recién cuando quien llama lleva SILENCIO_PARA_RESPONDER
  segundos callado.
- Si quien llama no dice nada, a los ESPERA_SIN_RESPUESTA segundos siguen solos.
"""

from __future__ import annotations

import asyncio
import random
import time
import wave
from pathlib import Path

import numpy as np
from loguru import logger
from pipecat.frames.frames import EndFrame, Frame, InputAudioRawFrame, OutputAudioRawFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.transports.sip.connection import SIPConnection
from pipecat.transports.sip.transport import SIPParams, SIPTransport
from pipecat.workers.runner import WorkerRunner

from .config import Config

TASA = 8000                      # los audios de sonidos/ son 8 kHz mono 16 bits
TRAMO_S = 0.02                   # 20 ms
UMBRAL_VOZ = 300                 # RMS; en la prueba: silencio ≈ 8, voz 2.000–8.000
VOZ_PARA_CORTAR_S = 0.12         # tanta voz seguida corta al abuelito
SILENCIO_PARA_RESPONDER = 2.0    # segundos callado antes de que respondan
ESPERA_SIN_RESPUESTA = 6.0       # si no dice nada, siguen solos
DURACION_S = 55                  # si Asterisk no dice cuánto queda (X-Aduana-Restante)
CARPETA = Path(__file__).resolve().parents[1] / "sonidos"
REACCIONES = ["p05", "p06", "p10", "p11", "p12"]          # primera respuesta a quien se presentó
LOCURAS = [[f"f{n:02d}"] for n in range(1, 41)]
CHISTES = [[f"j{n:02d}a", f"j{n:02d}b"] for n in range(1, 41)]  # pregunta, (turno), remate
RISAS_FINALES = ["risa-final-a", "risa-final-b", "risa-final-c"]


def duracion(nombre: str) -> float:
    with wave.open(str(CARPETA / f"{nombre}.wav"), "rb") as w:
        return w.getnframes() / w.getframerate()


def leer(nombre: str) -> bytes:
    with wave.open(str(CARPETA / f"{nombre}.wav"), "rb") as w:
        return w.readframes(w.getnframes())


def rms(audio: bytes) -> float:
    if not audio:
        return 0.0
    m = np.frombuffer(audio, dtype=np.int16).astype(np.float32)
    return float(np.sqrt(np.mean(m * m))) if m.size else 0.0


class Oido:
    """Estado de quien llama: si habla ahora y desde cuándo está callado."""

    def __init__(self):
        self.voz_seguida = 0.0
        self.hablando = False
        self.ultima_voz = 0.0         # monotonic de la última vez que habló
        self.hablo_desde = 0.0        # monotonic del inicio del habla actual

    def escuchar(self, audio: bytes, tasa: int, ahora: float):
        dur = len(audio) / 2 / tasa
        if rms(audio) > UMBRAL_VOZ:
            self.voz_seguida += dur
            self.ultima_voz = ahora
            if not self.hablando and self.voz_seguida >= VOZ_PARA_CORTAR_S:
                self.hablando = True
                self.hablo_desde = ahora
        else:
            self.voz_seguida = 0.0
            if self.hablando and ahora - self.ultima_voz >= 0.3:
                self.hablando = False

    def callado_hace(self, ahora: float) -> float:
        return ahora - self.ultima_voz if self.ultima_voz else 1e9


class Abuelitos(FrameProcessor):
    def __init__(self, duracion: float = DURACION_S):
        super().__init__()
        self.oido = Oido()
        self.duracion = duracion
        self.tarea: asyncio.Task | None = None
        self.fin = float("inf")
        self.al_terminar = None

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, InputAudioRawFrame):
            self.oido.escuchar(frame.audio, frame.sample_rate, time.monotonic())
            return  # la voz de quien llama no se reenvía
        await self.push_frame(frame, direction)

    def empezar(self):
        self.tarea = asyncio.create_task(self._guion())

    async def _decir(self, nombre: str, cortable: bool = True) -> bool:
        """Reproduce un audio a tiempo real. Devuelve False si lo cortaron."""
        audio = leer(nombre)
        paso = int(TASA * TRAMO_S) * 2
        inicio = time.monotonic()
        for i, pos in enumerate(range(0, len(audio), paso)):
            if cortable and self.oido.hablando:
                logger.info(f"Abuelitos: {nombre} cortado a {time.monotonic() - inicio:.1f} s (habló encima)")
                return False
            await self.push_frame(OutputAudioRawFrame(audio=audio[pos:pos + paso], sample_rate=TASA, num_channels=1))
            # Va ~60 ms adelantado para que no haya cortes, sin acumular cola.
            espera = inicio + (i + 1) * TRAMO_S - 0.06 - time.monotonic()
            if espera > 0:
                await asyncio.sleep(espera)
        return True

    async def _esperar_turno(self, inicio_frase: float, fin_frase: float):
        """Espera a que quien llama termine (2 s callado). Si no dijo nada desde que
        empezó la frase, siguen solos a los ESPERA_SIN_RESPUESTA segundos."""
        while True:
            await asyncio.sleep(TRAMO_S)
            ahora = time.monotonic()
            if ahora >= self.fin:        # se acaba el tiempo: va la risa final
                return
            if self.oido.ultima_voz > inicio_frase:
                if not self.oido.hablando and self.oido.callado_hace(ahora) >= SILENCIO_PARA_RESPONDER:
                    return
            elif ahora - fin_frase >= ESPERA_SIN_RESPUESTA:
                return

    async def _turno(self, nombre: str):
        inicio = time.monotonic()
        await self._decir(nombre)
        await self._esperar_turno(inicio, time.monotonic())

    async def _guion(self):
        """Reacción, luego locuras y chistes al azar (todos los audios), y la risa final
        antes de que se acabe el tiempo (Héctor: máx. 59 s desde que se contesta)."""
        risa = random.choice(RISAS_FINALES)
        fin = self.fin = time.monotonic() + self.duracion - duracion(risa) - 0.3
        bolsa = LOCURAS + CHISTES
        random.shuffle(bolsa)
        try:
            await self._turno(random.choice(REACCIONES))
            for partes in bolsa:
                # Solo empieza lo que alcanza a terminar (más un respiro de 2 s por turno).
                if time.monotonic() + sum(duracion(p) for p in partes) + 2.0 * (len(partes) - 1) > fin:
                    break
                for p in partes:
                    await self._turno(p)
                    if time.monotonic() > fin:
                        break
            await self._decir(risa, cortable=False)
            await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            return
        if self.al_terminar:
            await self.al_terminar()


async def atender_una_llamada(cfg: Config, almacen, avisos, ranura: int):
    conexion = SIPConnection(user="abuelos", domain=cfg.sip_dominio, password=cfg.sip_password, **cfg.ajustes_sip())
    transport = SIPTransport(conexion, SIPParams(audio_in_enabled=True, audio_out_enabled=True, auto_answer=False))
    abuelitos = Abuelitos()
    pipeline = Pipeline([transport.input(), abuelitos, transport.output()])
    worker = PipelineWorker(pipeline, params=PipelineParams(audio_in_sample_rate=TASA, audio_out_sample_rate=TASA),
                            idle_timeout_secs=None)

    async def terminar():
        await worker.queue_frame(EndFrame())
    abuelitos.al_terminar = terminar

    @transport.connection.event_handler("incoming")
    async def al_entrar(connection, llamada):
        cabeceras = llamada.get("sipHeaders", {}) or {}
        try:
            abuelitos.duracion = max(8.0, float(cabeceras.get("X-Aduana-Restante", DURACION_S)) - 1.0)
        except ValueError:
            abuelitos.duracion = DURACION_S
        logger.info(f"Abuelitos grabados: llamada entrante (ranura {ranura}), quedan {abuelitos.duracion:.0f} s")
        await connection.answer()

    @transport.event_handler("on_client_connected")
    async def al_conectar(_t, _p):
        abuelitos.empezar()

    @transport.event_handler("on_client_disconnected")
    async def al_colgar(_t, _p):
        if abuelitos.tarea:
            abuelitos.tarea.cancel()
        await worker.queue_frame(EndFrame())

    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)
    logger.info(f"Abuelitos ranura {ranura} lista")
    await runner.run()
