"""Cada llamada con SU cliente: de quién es, a qué celular va y con qué personaje y listas se atiende.

Todos los clientes desvían al mismo número de la Aduana. Aquí se junta lo que antes era de un solo
dueño (MOVIL_TITULAR, OWNER_ID y los ajustes del .env):

- `identificar()`: de quién es la llamada. Se averigua una vez y vale hasta que cuelga.
- `config_de()`: la configuración con los datos y ajustes de ese cliente. Los del .env (listas, nombre,
  personaje) son solo de la línea del titular; ningún otro cliente los hereda.
- `movil()`: a qué celular se pasa su llamada.

Regla: si no se sabe con seguridad de quién es, no la atiende nadie. Es mejor perder una llamada
que pasársela, o contársela, a otro cliente.
"""

from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path

import httpx
from loguru import logger

from .almacen import normalizar
from .config import Config, config
from .correlacion import Resultado, correlador
from .ventas import ventas

# Con lo que empieza un cliente nuevo; los mismos valores que trae la app (Ajustes.kt).
INICIALES = {
    "personaje": "teofilo", "nivel_picardia": 0, "trolear_cobranza": True, "trolear_spam": True,
    "minutos_max_troleo": 1.0, "lista_blanca": [], "lista_negra": [],
    "palabras_permitidas": ["pedido", "delivery", "obra"],
    "palabras_bloqueadas": ["préstamo", "tarjeta de crédito", "seguro", "encuesta"],
}


# ---------- dónde se guardan los ajustes ----------

class AlmacenAjustes:
    """En memoria y, si se le da una ruta, también en un JSON que sobrevive al reinicio."""

    def __init__(self, ruta: str = ""):
        self.ruta = Path(ruta) if ruta else None
        self.datos: dict[str, dict] = {}
        if self.ruta and self.ruta.exists():
            self.datos = json.loads(self.ruta.read_text(encoding="utf-8"))

    async def leer(self, usuario_id: str) -> dict:
        return dict(self.datos.get(usuario_id, {}))

    async def guardar(self, usuario_id: str, ajustes: dict):
        self.datos[usuario_id] = dict(ajustes)
        if not self.ruta:
            return
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        temporal = self.ruta.with_suffix(".tmp")
        temporal.write_text(json.dumps(self.datos, ensure_ascii=False, indent=1), encoding="utf-8")
        temporal.chmod(0o600)
        os.replace(temporal, self.ruta)


class AlmacenAjustesSupabase:
    """Tabla aduana_ajustes de supabase/015_aduana_ajustes.sql, con la service key."""

    def __init__(self, url: str, key: str):
        self.url = url.rstrip("/") + "/rest/v1/aduana_ajustes"
        self.cliente = httpx.AsyncClient(
            headers={"apikey": key, "Authorization": f"Bearer {key}"}, timeout=5.0)

    async def leer(self, usuario_id: str) -> dict:
        r = await self.cliente.get(self.url, params={"usuario_id": f"eq.{usuario_id}", "select": "ajustes"})
        r.raise_for_status()
        filas = r.json()
        return filas[0]["ajustes"] if filas else {}

    async def guardar(self, usuario_id: str, ajustes: dict):
        r = await self.cliente.post(self.url, json={"usuario_id": usuario_id, "ajustes": ajustes},
                                    headers={"Prefer": "resolution=merge-duplicates,return=minimal"})
        r.raise_for_status()


def crear_almacen_ajustes(url: str, key: str, ruta: str):
    return AlmacenAjustesSupabase(url, key) if url and key else AlmacenAjustes(ruta)


class Clientes:
    def __init__(self, almacen=None):
        self.almacen = almacen or AlmacenAjustes()

    # ---------- de quién es ----------
    async def identificar(self, llamada: str, numero: str, diversion: str = "", history: str = "") -> Resultado:
        r = await correlador.de_llamada(llamada, numero, diversion, history)
        if r.metodo == "sin_dato" and (solo := self._unico()):
            # Con un solo cliente no hay con quién confundirse: el desvío no hace falta.
            r = Resultado(solo, "unico")
            correlador.recordar(llamada, r)
        return r

    @staticmethod
    def _unico() -> str | None:
        clientes = set(correlador.telefonos.values()) or {config.titular_id}
        return next(iter(clientes)) if len(clientes) == 1 else None

    @staticmethod
    def movil(usuario_id: str | None) -> str:
        """Su celular, o "" si no se conoce. Sale de su cuenta, nunca de lo que diga la llamada."""
        if usuario_id == config.titular_id and config.movil_titular:
            return normalizar(config.movil_titular)
        return next((tel for tel, u in correlador.telefonos.items() if u == usuario_id), "")

    # ---------- cómo se atiende ----------
    async def ajustes(self, usuario_id: str) -> dict:
        base = {k: getattr(config, k) for k in INICIALES} if usuario_id == config.titular_id else INICIALES
        try:
            propios = await self.almacen.leer(usuario_id)
        except httpx.HTTPError as e:
            logger.warning(f"Ajustes de {usuario_id} no disponibles, van los iniciales: {e}")
            propios = {}
        return base | {k: v for k, v in propios.items() if k in INICIALES}

    async def cambiar(self, usuario_id: str, cambios: dict):
        await self.almacen.guardar(usuario_id, await self.almacen.leer(usuario_id) | cambios)

    async def config_de(self, usuario_id: str) -> Config:
        """La configuración de siempre, pero con este cliente como titular."""
        nombre = config.titular_nombre
        if usuario_id != config.titular_id:
            nombre = await ventas.nombre_de(usuario_id) or "el titular"
        return replace(config, titular_id=usuario_id, titular_nombre=nombre,
                       telefono_titular=self.movil(usuario_id), **await self.ajustes(usuario_id))


clientes = Clientes()
