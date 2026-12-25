"""Planes de Aduana IA: qué incluye cada uno, cuál tiene cada cliente y cuántas troleadas le quedan.

Tarifario aprobado por Héctor el 18-dic-2026. Dos reglas que cuidan la plata:

- ELEGIR no es PAGAR. Elegir un plan pagado lo deja «pendiente»; solo `activar()` lo enciende,
  y esa ruta pide PLANES_TOKEN, que la app no conoce. Así nadie se regala un plan.
- No hay plan gratis: todos pagan primero. Los 7 días con devolución están en ventas.py.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path

import httpx
from loguru import logger

from .portero import LIMA, mes_actual

# Cambia cuando cambie lo que el cliente acepta: R.string.plan_reglas (android) o los Términos y la
# Política de Privacidad. Va igual en herramientas/legal/datos.json y en Legal.VERSION (android).
VERSION_REGLAS = "2026-12-25"


@dataclass(frozen=True)
class Plan:
    clave: str
    nombre: str
    precio: float            # soles al mes, con IGV
    troleadas: int           # en vivo (IA) al mes
    audios_whatsapp: int = 0
    elige_numeros: bool = False  # el cliente marca a quién trolear
    recomendado: bool = False


PLANES = {p.clave: p for p in (
    Plan("basico", "Básico", 19.90, 10),
    Plan("plus", "Plus", 29.90, 30, audios_whatsapp=10, recomendado=True),
    Plan("full", "Full", 39.90, 60, audios_whatsapp=20, elige_numeros=True),
)}


@dataclass(frozen=True)
class Suscripcion:
    usuario_id: str
    plan: str = ""                 # el que está o estuvo encendido
    vence: str = ""                # ISO con zona horaria
    pendiente: str = ""            # elegido, falta el pago
    reglas_version: str = ""       # qué texto aceptó y cuándo
    reglas_aceptadas: str = ""

    def activo(self, ahora: datetime) -> Plan | None:
        if self.plan in PLANES and self.vence and datetime.fromisoformat(self.vence) > ahora:
            return PLANES[self.plan]
        return None


class PlanInvalido(ValueError):
    """Lo que pide el cliente no se puede; el mensaje se le muestra tal cual."""


# ---------- dónde se guarda ----------

def _suscripcion(usuario_id: str, datos: dict | None) -> Suscripcion:
    """Ignora lo que ya no se usa (la vieja columna `prueba_usada`)."""
    datos = datos or {}
    campos = {k: datos[k] for k in Suscripcion.__dataclass_fields__ if datos.get(k) is not None}
    return Suscripcion(**{"usuario_id": usuario_id, **campos})


class AlmacenPlanes:
    """En memoria y, si se le da una ruta, también en un JSON que sobrevive al reinicio."""

    def __init__(self, ruta: str = ""):
        self.ruta = Path(ruta) if ruta else None
        self.datos: dict = {"suscripciones": {}, "usos": {}, "pagos": {}}
        if self.ruta and self.ruta.exists():
            self.datos = json.loads(self.ruta.read_text(encoding="utf-8"))

    def _escribir(self):
        if not self.ruta:
            return
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        temporal = self.ruta.with_suffix(".tmp")
        temporal.write_text(json.dumps(self.datos, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporal, self.ruta)

    async def leer(self, usuario_id: str) -> Suscripcion:
        d = self.datos["suscripciones"].get(usuario_id)
        return _suscripcion(usuario_id, d)

    async def guardar(self, s: Suscripcion):
        self.datos["suscripciones"][s.usuario_id] = asdict(s)
        self._escribir()

    async def usos(self, usuario_id: str, periodo: str) -> int:
        return self.datos["usos"].get(f"{usuario_id}|{periodo}", 0)

    async def sumar(self, usuario_id: str, periodo: str):
        k = f"{usuario_id}|{periodo}"
        self.datos["usos"][k] = self.datos["usos"].get(k, 0) + 1
        self._escribir()

    async def dueno_del_pago(self, operacion: str) -> str | None:
        return self.datos["pagos"].get(operacion)

    async def registrar_pago(self, operacion: str, usuario_id: str, plan: str, vence: str):
        self.datos["pagos"][operacion] = usuario_id
        self._escribir()


class AlmacenPlanesSupabase:
    """Tablas de supabase/004_planes.sql, con la service key."""

    def __init__(self, url: str, key: str):
        self.base = url.rstrip("/") + "/rest/v1"
        self.cliente = httpx.AsyncClient(
            headers={"apikey": key, "Authorization": f"Bearer {key}"}, timeout=5.0)

    async def _fila(self, tabla: str, filtros: dict) -> dict | None:
        r = await self.cliente.get(f"{self.base}/{tabla}", params={k: f"eq.{v}" for k, v in filtros.items()})
        r.raise_for_status()
        filas = r.json()
        return filas[0] if filas else None

    async def _enviar(self, ruta: str, cuerpo: dict, prefer: str = "return=minimal"):
        r = await self.cliente.post(f"{self.base}/{ruta}", json=cuerpo, headers={"Prefer": prefer})
        r.raise_for_status()

    async def leer(self, usuario_id: str) -> Suscripcion:
        fila = await self._fila("aduana_suscripciones", {"usuario_id": usuario_id})
        return _suscripcion(usuario_id, fila)

    async def guardar(self, s: Suscripcion):
        cuerpo = {k: (None if v == "" else v) for k, v in asdict(s).items()}
        await self._enviar("aduana_suscripciones", cuerpo, "resolution=merge-duplicates,return=minimal")

    async def usos(self, usuario_id: str, periodo: str) -> int:
        fila = await self._fila("aduana_troleadas", {"usuario_id": usuario_id, "periodo": periodo})
        return fila["usadas"] if fila else 0

    async def sumar(self, usuario_id: str, periodo: str):
        await self._enviar("rpc/sumar_troleada", {"p_usuario": usuario_id, "p_periodo": periodo})

    async def dueno_del_pago(self, operacion: str) -> str | None:
        fila = await self._fila("aduana_pagos", {"operacion": operacion})
        return fila["usuario_id"] if fila else None

    async def registrar_pago(self, operacion: str, usuario_id: str, plan: str, vence: str):
        await self._enviar("aduana_pagos", {"operacion": operacion, "usuario_id": usuario_id,
                                            "plan": plan, "vence": vence})


def crear_almacen_planes(url: str, key: str, ruta: str):
    return AlmacenPlanesSupabase(url, key) if url and key else AlmacenPlanes(ruta)


# ---------- reglas ----------

class Planes:
    def __init__(self, almacen=None):
        self.almacen = almacen or AlmacenPlanes()

    async def elegir(self, usuario_id: str, clave: str, acepta_reglas: bool,
                     ahora: datetime | None = None) -> Suscripcion:
        ahora = ahora or datetime.now(LIMA)
        if clave not in PLANES:
            raise PlanInvalido("Ese plan no existe.")
        if not acepta_reglas:
            raise PlanInvalido("Primero acepta las reglas del plan.")
        s = await self.almacen.leer(usuario_id)
        activo = s.activo(ahora)
        s = replace(s, reglas_version=VERSION_REGLAS, reglas_aceptadas=ahora.isoformat())
        if activo and activo.clave == clave:
            s = replace(s, pendiente="")          # se queda con el que ya tiene
        else:
            s = replace(s, pendiente=clave)       # el plan actual sigue hasta que se confirme el pago
        await self.almacen.guardar(s)
        return s

    async def activar(self, usuario_id: str, clave: str, vence: datetime, operacion: str,
                      ahora: datetime | None = None) -> Suscripcion:
        """Pago confirmado. Repetir la misma operación no cambia nada."""
        ahora = ahora or datetime.now(LIMA)
        if clave not in PLANES:
            raise PlanInvalido("Ese plan no existe.")
        if vence.tzinfo is None or vence <= ahora:
            raise PlanInvalido("La fecha de vencimiento debe ser futura y llevar zona horaria.")
        dueno = await self.almacen.dueno_del_pago(operacion)
        if dueno is not None and dueno != usuario_id:
            raise PlanInvalido("Esa operación ya se usó para otro cliente.")
        s = await self.almacen.leer(usuario_id)
        if dueno is None:
            s = replace(s, plan=clave, vence=vence.isoformat(), pendiente="")
            # Primero el plan: si falla lo segundo, el reintento lo repite igual y el cliente no pierde su pago.
            await self.almacen.guardar(s)
            await self.almacen.registrar_pago(operacion, usuario_id, clave, vence.isoformat())
        return s

    async def apagar(self, usuario_id: str):
        """Se desafilió con devolución: queda sin plan desde este momento."""
        s = await self.almacen.leer(usuario_id)
        await self.almacen.guardar(replace(s, plan="", vence="", pendiente=""))

    async def estado(self, usuario_id: str, ahora: datetime | None = None) -> dict:
        """Lo que muestra la app en «Mi plan»."""
        ahora = ahora or datetime.now(LIMA)
        s = await self.almacen.leer(usuario_id)
        plan = s.activo(ahora)
        usadas = await self.almacen.usos(usuario_id, mes_actual(ahora)) if plan else 0
        tope = plan.troleadas if plan else 0
        return {
            "plan": plan.clave if plan else "",
            "vencido": bool(s.plan) and plan is None,
            "vence": s.vence if plan else "",
            "pendiente": s.pendiente,
            "troleadas_tope": tope,
            "troleadas_quedan": max(0, tope - usadas),
        }

    async def troleo(self, usuario_id: str, ahora: datetime | None = None) -> str:
        """Cómo se atiende a un molestoso: "ia" (en vivo), "grabado" o "colgar"."""
        ahora = ahora or datetime.now(LIMA)
        try:
            plan = (await self.almacen.leer(usuario_id)).activo(ahora)
            if plan is None:
                return "colgar"
            quedan = await self.almacen.usos(usuario_id, mes_actual(ahora)) < plan.troleadas
        except httpx.HTTPError as e:
            # Sin base de datos no se sabe el plan: grabados, que no gastan IA.
            logger.warning(f"Plan de {usuario_id} no disponible: {e}")
            return "grabado"
        return "ia" if quedan else "grabado"

    async def contar(self, usuario_id: str, tipo: str, ahora: datetime | None = None):
        """Descuenta una troleada. Las grabadas no tienen tope: solo cuentan las en vivo."""
        ahora = ahora or datetime.now(LIMA)
        try:
            plan = (await self.almacen.leer(usuario_id)).activo(ahora)
            if plan and tipo == "ia":
                await self.almacen.sumar(usuario_id, mes_actual(ahora))
        except httpx.HTTPError as e:
            logger.error(f"No se descontó la troleada de {usuario_id}: {e}")


planes = Planes()
