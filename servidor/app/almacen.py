"""Acceso a datos: reputación de números y registro de llamadas.

Dos implementaciones con la misma interfaz:
- AlmacenSupabase: producción (REST de Supabase con la service key).
- AlmacenMemoria: pruebas y modo sin base de datos.
"""

from __future__ import annotations

import os
import re
import time
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone

import httpx
from loguru import logger


def normalizar(numero: str) -> str:
    """Deja solo dígitos y quita el 51 de Perú: 'sip:+51999111222@x' -> '999111222'."""
    m = re.search(r"sip:([^@;>]+)", numero or "")
    base = m.group(1) if m else (numero or "")
    digitos = re.sub(r"\D", "", base)
    if digitos.startswith("0051"):
        digitos = digitos[2:]
    if digitos.startswith("51") and len(digitos) >= 10:
        resto = digitos[2:]
        # celular: 9 dígitos que empiezan con 9; fijo: se le pone el 0 del código de área
        return resto if (len(resto) == 9 and resto.startswith("9")) else "0" + resto
    return digitos


@dataclass
class Reputacion:
    reportes_spam: int = 0
    usuarios_distintos_ultima_hora: int = 0
    vecinos_spam: int = 0
    llamadas_hoy_al_usuario: int = 0
    visto_antes: bool = False


@dataclass
class RegistroLlamada:
    usuario_id: str
    numero: str
    categoria: str
    puntaje: int
    accion: str
    motivos: list[str]
    nombre_declarado: str = ""
    empresa: str = ""
    motivo_declarado: str = ""
    silencio_inicial_ms: int | None = None
    duracion_s: float = 0.0
    colgo_rapido: bool = False
    infraccion_horario: bool = False
    transcripcion: str = ""
    grabacion: str = ""
    mensaje: str = ""


class AlmacenMemoria:
    def __init__(self):
        self.llamadas: list[dict] = []
        self.reportes: dict[str, int] = defaultdict(int)
        self.bromas: list[dict] = []

    async def reputacion(self, numero: str, usuario_id: str) -> Reputacion:
        ahora = time.time()
        propias = [l for l in self.llamadas if l["numero"] == numero]
        hora = {l["usuario_id"] for l in propias if ahora - l["_ts"] < 3600}
        hoy = [l for l in propias if l["usuario_id"] == usuario_id and ahora - l["_ts"] < 86400]
        prefijo = numero[:-2]
        vecinos = {n for n, c in self.reportes.items() if c > 0 and n != numero and n.startswith(prefijo)}
        return Reputacion(
            reportes_spam=self.reportes.get(numero, 0),
            usuarios_distintos_ultima_hora=len(hora),
            vecinos_spam=len(vecinos),
            llamadas_hoy_al_usuario=len(hoy),
            visto_antes=bool(propias),
        )

    async def registrar_llegada(self, numero: str, usuario_id: str):
        self.llamadas.append({"numero": numero, "usuario_id": usuario_id, "_ts": time.time(), "accion": "entrante"})

    async def guardar_llamada(self, reg: RegistroLlamada):
        self.llamadas.append({**asdict(reg), "_ts": time.time()})
        if reg.accion in ("pirata", "escudo", "colgar") or reg.colgo_rapido:
            self.reportes[reg.numero] += 1

    async def subir_grabacion(self, ruta_local: str, nombre: str) -> str:
        return ruta_local

    async def borrar_viejas(self, dias: int, dias_evidencia: int) -> int:
        return 0  # en memoria nada dura tanto

    # ---------- bromas a contactos (ver bromas.py) ----------
    async def aceptar_broma(self, usuario_id: str, numero: str, version: str, texto: str):
        self.bromas.append({"usuario_id": usuario_id, "numero": numero, "version": version, "texto": texto,
                            "aceptado": datetime.now(timezone.utc), "retirado": None})

    async def quitar_broma(self, usuario_id: str, numero: str):
        for b in self.bromas:
            if b["usuario_id"] == usuario_id and b["numero"] == numero and b["retirado"] is None:
                b["retirado"] = datetime.now(timezone.utc)

    async def broma_aceptada(self, usuario_id: str, numero: str, version: str) -> bool:
        return any(b["usuario_id"] == usuario_id and b["numero"] == numero and b["version"] == version
                   and b["retirado"] is None for b in self.bromas)


class AlmacenSupabase:
    def __init__(self, url: str, key: str):
        self.base = url.rstrip("/")
        self.cliente = httpx.AsyncClient(
            headers={"apikey": key, "Authorization": f"Bearer {key}"}, timeout=8.0
        )

    async def reputacion(self, numero: str, usuario_id: str) -> Reputacion:
        try:
            r = await self.cliente.post(
                f"{self.base}/rest/v1/rpc/reputacion_numero",
                json={"p_numero": numero, "p_usuario": usuario_id},
            )
            r.raise_for_status()
            filas = r.json()
            d = filas[0] if isinstance(filas, list) and filas else (filas or {})
            return Reputacion(**{k: d[k] for k in Reputacion.__dataclass_fields__ if k in d})
        except Exception as e:  # sin base de datos no se cae la llamada
            logger.warning(f"Reputación no disponible para {numero}: {e}")
            return Reputacion()

    async def registrar_llegada(self, numero: str, usuario_id: str):
        try:
            await self.cliente.post(
                f"{self.base}/rest/v1/llamadas",
                json={"usuario_id": usuario_id, "numero": numero, "accion": "entrante"},
                headers={"Prefer": "return=minimal"},
            )
        except Exception as e:
            logger.warning(f"No se registró la llegada: {e}")

    async def guardar_llamada(self, reg: RegistroLlamada):
        try:
            r = await self.cliente.post(
                f"{self.base}/rest/v1/llamadas", json=asdict(reg), headers={"Prefer": "return=minimal"}
            )
            r.raise_for_status()
        except Exception as e:
            logger.error(f"No se guardó la llamada: {e}")

    async def subir_grabacion(self, ruta_local: str, nombre: str) -> str:
        try:
            with open(ruta_local, "rb") as f:
                r = await self.cliente.post(
                    f"{self.base}/storage/v1/object/grabaciones/{nombre}",
                    content=f.read(),
                    headers={"Content-Type": "application/octet-stream", "x-upsert": "true"},
                )
            r.raise_for_status()
            return f"grabaciones/{nombre}"
        except Exception as e:
            logger.error(f"No se subió la grabación: {e}")
            return ruta_local

    async def borrar_viejas(self, dias: int, dias_evidencia: int) -> int:
        """Quita la grabación, la transcripción y el mensaje de llamadas vencidas (la fila queda: sirve
        para reconocer el número). La evidencia de cobranza en horario prohibido dura dias_evidencia."""
        total = 0
        for evidencia, plazo in ((False, dias), (True, dias_evidencia)):
            limite = (datetime.now(timezone.utc) - timedelta(days=plazo)).isoformat()
            while True:
                r = await self.cliente.get(f"{self.base}/rest/v1/llamadas", params={
                    "select": "id,grabacion", "creado": f"lt.{limite}", "limit": "100",
                    "infraccion_horario": "is.true" if evidencia else "not.is.true",
                    "or": "(grabacion.not.is.null,transcripcion.not.is.null,mensaje.not.is.null)"})
                r.raise_for_status()
                filas = r.json()
                if not filas:
                    break
                nombres = [os.path.basename(f["grabacion"]) for f in filas if f["grabacion"]]
                if nombres:
                    # Primero el audio: si esto falla, la fila sigue apuntando a él y mañana se reintenta.
                    r = await self.cliente.request("DELETE", f"{self.base}/storage/v1/object/grabaciones",
                                                   json={"prefixes": nombres})
                    r.raise_for_status()
                ids = ",".join(str(f["id"]) for f in filas)
                r = await self.cliente.patch(f"{self.base}/rest/v1/llamadas", params={"id": f"in.({ids})"},
                                             json={"grabacion": None, "transcripcion": None, "mensaje": None},
                                             headers={"Prefer": "return=minimal"})
                r.raise_for_status()
                total += len(filas)
        return total

    # ---------- bromas a contactos (ver bromas.py) ----------
    # Estos tres lanzan el error: sin aceptación guardada y comprobada no hay broma.
    async def aceptar_broma(self, usuario_id: str, numero: str, version: str, texto: str):
        r = await self.cliente.post(
            f"{self.base}/rest/v1/bromas_contactos",
            json={"usuario_id": usuario_id, "numero": numero, "version": version, "texto": texto},
            headers={"Prefer": "return=minimal"},
        )
        r.raise_for_status()

    async def quitar_broma(self, usuario_id: str, numero: str):
        r = await self.cliente.patch(
            f"{self.base}/rest/v1/bromas_contactos",
            params={"usuario_id": f"eq.{usuario_id}", "numero": f"eq.{numero}", "retirado": "is.null"},
            json={"retirado": datetime.now(timezone.utc).isoformat()},
            headers={"Prefer": "return=minimal"},
        )
        r.raise_for_status()

    async def broma_aceptada(self, usuario_id: str, numero: str, version: str) -> bool:
        r = await self.cliente.get(
            f"{self.base}/rest/v1/bromas_contactos",
            params={"usuario_id": f"eq.{usuario_id}", "numero": f"eq.{numero}", "version": f"eq.{version}",
                    "retirado": "is.null", "select": "id", "limit": "1"},
        )
        r.raise_for_status()
        return bool(r.json())


def crear_almacen(url: str, key: str):
    if url and key:
        return AlmacenSupabase(url, key)
    logger.warning("Sin SUPABASE_URL/KEY: se usa almacén en memoria (los datos se pierden al reiniciar).")
    return AlmacenMemoria()
