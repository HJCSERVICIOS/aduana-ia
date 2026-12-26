"""Gemini Live que se conecta recién cuando entra la llamada.

pipecat abre la sesión de Gemini apenas arranca la ranura. Mientras espera una
llamada, Google la cierra por inactividad (error 1008) y pipecat va sumando
fallas; a la tercera la da por muerta. Si eso pasa a mitad de una llamada, la IA
repite el saludo (reconecta) o dice que no puede procesar la llamada.
Aquí la sesión se abre en conectar(), llamado al entrar la llamada, antes de
contestarla. Así nunca está ociosa y tampoco se paga nada mientras se espera.
"""

from __future__ import annotations

from pipecat.processors.frame_processor import FrameProcessorSetup
from pipecat.services.google.gemini_live.llm import GeminiLiveLLMService


class GeminiPerezoso(GeminiLiveLLMService):
    async def setup(self, setup: FrameProcessorSetup):
        # Igual que el original pero SIN conectar todavía.
        await super(GeminiLiveLLMService, self).setup(setup)

    def poner_libreto(self, voz: str, instrucciones: str):
        """Voz y libreto del cliente de esta llamada. Solo antes de conectar().

        Además de la configuración, pipecat guarda una copia del libreto con la que arma el primer
        mensaje: si no se cambia también, la IA saludaría en nombre del titular del .env."""
        self._settings.voice = voz
        self._settings.system_instruction = self._base_system_instruction = instrucciones

    async def conectar(self):
        self._consecutive_failures = 0
        await self._connect()
