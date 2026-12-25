"""Avisos a n8n (que a su vez manda WhatsApp) y espera de decisiones del titular."""

from __future__ import annotations

import asyncio

import httpx
from loguru import logger


class Avisos:
    """Manda eventos al webhook de n8n. Si no hay webhook, solo los registra en el log."""

    def __init__(self, webhook: str):
        self.webhook = webhook
        self.cliente = httpx.AsyncClient(timeout=6.0)
        # Otros que también oyen cada aviso (p. ej. el WhatsApp de Meta de la Secretaria, 25-dic).
        self.oyentes: list = []

    async def enviar(self, evento: str, datos: dict):
        carga = {"evento": evento, **datos}
        for oyente in self.oyentes:
            try:
                await oyente(evento, datos)
            except Exception as e:
                logger.exception(f"Un oyente de avisos falló ({evento}): {e}")
        if not self.webhook:
            logger.info(f"[aviso sin webhook] {carga}")
            return
        try:
            r = await self.cliente.post(self.webhook, json=carga)
            r.raise_for_status()
        except Exception as e:
            logger.error(f"No se pudo avisar a n8n ({evento}): {e}")


class Decisiones:
    """Sala de Espera: guarda la respuesta del titular (Sí/No) por llamada."""

    def __init__(self):
        self._esperas: dict[str, asyncio.Future] = {}

    def abrir(self, llamada_id: str) -> asyncio.Future:
        fut = asyncio.get_running_loop().create_future()
        self._esperas[llamada_id] = fut
        return fut

    def resolver(self, llamada_id: str, decision: str) -> bool:
        fut = self._esperas.pop(llamada_id, None)
        if fut is None or fut.done():
            return False
        fut.set_result(decision)
        return True

    def cerrar(self, llamada_id: str):
        fut = self._esperas.pop(llamada_id, None)
        if fut and not fut.done():
            fut.cancel()


decisiones = Decisiones()
