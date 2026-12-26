"""Avisos a n8n (que a su vez manda WhatsApp) y espera de decisiones del titular."""

from __future__ import annotations

import asyncio

import httpx
from loguru import logger


class Avisos:
    """Manda eventos al webhook de n8n. Si no hay webhook, solo los registra en el log."""

    def __init__(self, webhook: str, clave: str = ""):
        self.webhook = webhook
        self.cliente = httpx.AsyncClient(timeout=6.0, headers={"X-Aduana-Clave": clave} if clave else {})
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
            # Nunca el contenido: lleva códigos de entrada, recados y celulares.
            logger.info(f"[aviso sin webhook] {evento} ({', '.join(sorted(datos))})")
            return
        try:
            r = await self.cliente.post(self.webhook, json=carga)
            r.raise_for_status()
        except Exception as e:
            r = getattr(e, "response", None)   # sin la dirección del webhook, que es secreta
            logger.error(f"No se pudo avisar a n8n ({evento}): {f'HTTP {r.status_code}' if r is not None else type(e).__name__}")


class Decisiones:
    """Sala de Espera: guarda la respuesta del titular (Sí/No) por llamada, y de quién es cada llamada."""

    def __init__(self):
        self._esperas: dict[str, asyncio.Future] = {}
        self._celulares: dict[str, str] = {}

    def abrir(self, llamada_id: str, celular: str = "") -> asyncio.Future:
        fut = asyncio.get_running_loop().create_future()
        self._esperas[llamada_id] = fut
        self._celulares[llamada_id] = celular
        return fut

    def es_de(self, llamada_id: str, celular: str) -> bool:
        """¿Ese celular es el del cliente que está esperando esta llamada?"""
        return bool(celular) and self._celulares.get(llamada_id) == celular

    def resolver(self, llamada_id: str, decision: str) -> bool:
        self._celulares.pop(llamada_id, None)
        fut = self._esperas.pop(llamada_id, None)
        if fut is None or fut.done():
            return False
        fut.set_result(decision)
        return True

    def cerrar(self, llamada_id: str):
        self._celulares.pop(llamada_id, None)
        fut = self._esperas.pop(llamada_id, None)
        if fut and not fut.done():
            fut.cancel()


decisiones = Decisiones()
