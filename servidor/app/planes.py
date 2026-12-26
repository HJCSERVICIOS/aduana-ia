"""Planes de Aduana IA: qué incluye cada uno, cuál tiene cada cliente y cuántas troleadas le quedan.

Tarifario aprobado por Héctor el 18-dic-2026. Dos reglas que cuidan la plata:

- ELEGIR no es PAGAR. Elegir un plan pagado lo deja «pendiente»; solo `activar()` lo enciende,
  y esa ruta pide PLANES_TOKEN, que la app no conoce. Así nadie se regala un plan.
  Además exige el monto completo, un pago enciende un solo plan aunque llegue varias veces a la
  vez, y si el pago se devuelve, `anular()` apaga el plan.
- No hay plan gratis: todos pagan primero. Los 7 días con devolución están en ventas.py.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path

import httpx
from loguru import logger

from .portero import LIMA, mes_actual

# Un pago es de un mes: ninguno puede encender un plan por más días que estos.
MAX_DIAS_POR_PAGO = 40
OPERACION = re.compile(r"^[A-Z0-9._:\-]{6,200}$")
# Cambia cuando cambie lo que el cliente acepta: R.string.plan_reglas (android) o los Términos y la
# Política de Privacidad. Va igual en herramientas/legal/datos.json y en Legal.VERSION (android).
VERSION_REGLAS = "2026-12-26"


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
    operacion: str = ""            # pago que encendió el plan vigente
    regalo_hasta: str = ""         # hasta cuándo tiene una troleada gratis al día (sus 7 días de prueba)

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
        temporal.chmod(0o600)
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

    async def activar(self, operacion: str, usuario_id: str, plan: str, vence: str, monto: float) -> str:
        previo = self.datos["pagos"].get(operacion)
        if previo:
            if previo["usuario_id"] != usuario_id:
                return "ajeno"
            return "anulado" if previo["anulado"] else "repetido"
        s = replace(await self.leer(usuario_id), plan=plan, vence=vence, pendiente="", operacion=operacion)
        self.datos["pagos"][operacion] = {"usuario_id": usuario_id, "plan": plan, "vence": vence,
                                          "monto": monto, "anulado": False}
        await self.guardar(s)   # pago y plan van en la misma escritura
        return "activado"

    async def dueno_del_pago(self, operacion: str) -> str | None:
        pago = self.datos["pagos"].get(operacion)
        return pago["usuario_id"] if pago else None

    async def anular(self, operacion: str, ahora: datetime) -> str | None:
        pago = self.datos["pagos"].get(operacion)
        if not pago:
            return None
        pago["anulado"] = True
        s = await self.leer(pago["usuario_id"])
        if s.operacion == operacion:
            otros = [(op, p) for op, p in self.datos["pagos"].items()
                     if p["usuario_id"] == s.usuario_id and not p["anulado"]
                     and datetime.fromisoformat(p["vence"]) > ahora]
            if otros:
                op, p = otros[-1]
                s = replace(s, plan=p["plan"], vence=p["vence"], operacion=op)
            else:
                s = replace(s, vence=ahora.isoformat(), operacion="")
        await self.guardar(s)
        return s.usuario_id


class AlmacenPlanesSupabase:
    """Tablas de supabase/004_planes.sql y 010_aduana_seguridad.sql, con la service key."""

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
        return r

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

    async def activar(self, operacion: str, usuario_id: str, plan: str, vence: str, monto: float) -> str:
        r = await self._enviar("rpc/activar_plan_aduana", {
            "p_operacion": operacion, "p_usuario": usuario_id, "p_plan": plan,
            "p_vence": vence, "p_monto": monto})
        return r.json()

    async def dueno_del_pago(self, operacion: str) -> str | None:
        fila = await self._fila("aduana_pagos", {"operacion": operacion})
        return fila["usuario_id"] if fila else None

    async def anular(self, operacion: str, ahora: datetime) -> str | None:
        r = await self._enviar("rpc/anular_pago_aduana", {"p_operacion": operacion})
        return r.json()


def crear_almacen_planes(url: str, key: str, ruta: str):
    return AlmacenPlanesSupabase(url, key) if url and key else AlmacenPlanes(ruta)


# ---------- reglas ----------

def normalizar_operacion(operacion: str) -> str:
    """El mismo n.º escrito con espacios o minúsculas es el mismo pago."""
    op = (operacion or "").strip().upper()
    if not OPERACION.match(op):
        raise PlanInvalido("Número de operación inválido.")
    return op


class Planes:
    def __init__(self, almacen=None):
        self.almacen = almacen or AlmacenPlanes()
        # Un cambio a la vez (la API corre en un solo proceso): sin esto, elegir un plan mientras se
        # anula un pago podría volver a escribir el plan viejo, y dos llamadas a la vez pasarse del tope.
        self._candado = asyncio.Lock()

    async def elegir(self, usuario_id: str, clave: str, acepta_reglas: bool,
                     ahora: datetime | None = None) -> Suscripcion:
        async with self._candado:
            return await self._elegir(usuario_id, clave, acepta_reglas, ahora or datetime.now(LIMA))

    async def _elegir(self, usuario_id: str, clave: str, acepta_reglas: bool, ahora: datetime) -> Suscripcion:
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

    async def activar(self, usuario_id: str, clave: str, vence: datetime, operacion: str, monto: float,
                      ahora: datetime | None = None) -> Suscripcion:
        """Pago confirmado. Repetir la misma operación no cambia nada."""
        ahora = ahora or datetime.now(LIMA)
        if clave not in PLANES:
            raise PlanInvalido("Ese plan no existe.")
        # "not >=" y no "<": así un monto NaN tampoco pasa.
        if not monto + 0.005 >= PLANES[clave].precio:
            raise PlanInvalido(f"El monto no alcanza: {PLANES[clave].nombre} cuesta S/ {PLANES[clave].precio:.2f}.")
        if vence.tzinfo is None or vence <= ahora:
            raise PlanInvalido("La fecha de vencimiento debe ser futura y llevar zona horaria.")
        operacion = normalizar_operacion(operacion)
        async with self._candado:
            s = await self.almacen.leer(usuario_id)
            # El mes nuevo se suma al final del vigente, también si renueva con otro plan (ventas.py).
            desde = datetime.fromisoformat(s.vence) if s.activo(ahora) else ahora
            # Un reintento del mismo pago puede llegar cuando su plan ya está encendido: no suma días.
            if s.operacion != operacion and vence > desde + timedelta(days=MAX_DIAS_POR_PAGO):
                raise PlanInvalido(f"Un pago cubre un mes: el vencimiento no puede pasar de {MAX_DIAS_POR_PAGO} días.")
            r = await self.almacen.activar(operacion, usuario_id, clave, vence.isoformat(), monto)
            if r == "ajeno":
                raise PlanInvalido("Esa operación ya se usó para otro cliente.")
            if r == "anulado":
                raise PlanInvalido("Ese pago fue devuelto: ya no activa ningún plan.")
            return await self.almacen.leer(usuario_id)

    async def anular(self, operacion: str, ahora: datetime | None = None) -> str:
        """Devolución o contracargo: ese pago deja de valer y se apaga el plan que encendió. Da el cliente."""
        operacion = normalizar_operacion(operacion)
        async with self._candado:
            usuario = await self.almacen.anular(operacion, ahora or datetime.now(LIMA))
        if usuario is None:
            raise PlanInvalido("No hay ningún pago con esa operación.")
        return usuario

    async def apagar(self, usuario_id: str):
        """Se desafilió con devolución: queda sin plan desde este momento."""
        async with self._candado:
            s = await self.almacen.leer(usuario_id)
            await self.almacen.guardar(replace(s, plan="", vence="", pendiente="", operacion="", regalo_hasta=""))

    async def regalar(self, usuario_id: str, dias: int, ahora: datetime | None = None):
        """Una troleada en vivo gratis al día, además de las del plan. Cuenta hoy como el primer día."""
        hoy = (ahora or datetime.now(LIMA)).astimezone(LIMA).replace(hour=0, minute=0, second=0, microsecond=0)
        async with self._candado:
            s = await self.almacen.leer(usuario_id)
            await self.almacen.guardar(replace(s, regalo_hasta=(hoy + timedelta(days=dias)).isoformat()))

    async def _regalo_de_hoy(self, s: Suscripcion, ahora: datetime) -> str:
        """El periodo donde se anota la gratis de hoy, o "" si no tiene o ya la usó. No se acumulan."""
        if not s.regalo_hasta or ahora >= datetime.fromisoformat(s.regalo_hasta):
            return ""
        periodo = f"regalo-{ahora.astimezone(LIMA):%Y-%m-%d}"
        return "" if await self.almacen.usos(s.usuario_id, periodo) else periodo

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
            "regalo_hasta": s.regalo_hasta if plan and s.regalo_hasta and ahora < datetime.fromisoformat(s.regalo_hasta) else "",
            "regalo_hoy": bool(plan and await self._regalo_de_hoy(s, ahora)),
        }

    async def troleo(self, usuario_id: str, ahora: datetime | None = None) -> str:
        """Cómo se atiende a un molestoso: "ia" (en vivo), "grabado" o "colgar"."""
        ahora = ahora or datetime.now(LIMA)
        try:
            s = await self.almacen.leer(usuario_id)
            plan = s.activo(ahora)
            if plan is None:
                return "colgar"
            quedan = bool(await self._regalo_de_hoy(s, ahora)) or await self.almacen.usos(usuario_id, mes_actual(ahora)) < plan.troleadas
        except httpx.HTTPError as e:
            # Sin base de datos no se sabe el plan: grabados, que no gastan IA.
            logger.warning(f"Plan de {usuario_id} no disponible: {e}")
            return "grabado"
        return "ia" if quedan else "grabado"

    async def elige_numeros(self, usuario_id: str, ahora: datetime | None = None) -> bool:
        """¿Su plan vigente le deja elegir a quién trolear? Si no se puede comprobar, no."""
        try:
            plan = (await self.almacen.leer(usuario_id)).activo(ahora or datetime.now(LIMA))
        except httpx.HTTPError as e:
            logger.warning(f"Plan de {usuario_id} no disponible: {e}")
            return False
        return bool(plan and plan.elige_numeros)

    async def tomar(self, usuario_id: str, ahora: datetime | None = None) -> str:
        """Como troleo(), y la descuenta en el mismo paso: dos llamadas a la vez no gastan la misma."""
        async with self._candado:
            tipo = await self.troleo(usuario_id, ahora)
            if tipo != "colgar":
                await self.contar(usuario_id, tipo, ahora)
            return tipo

    async def contar(self, usuario_id: str, tipo: str, ahora: datetime | None = None):
        """Descuenta una troleada. Las grabadas no tienen tope: solo cuentan las en vivo."""
        ahora = ahora or datetime.now(LIMA)
        try:
            s = await self.almacen.leer(usuario_id)
            if s.activo(ahora) and tipo == "ia":   # primero la gratis, que mañana ya no vale
                await self.almacen.sumar(usuario_id, await self._regalo_de_hoy(s, ahora) or mes_actual(ahora))
        except httpx.HTTPError as e:
            logger.error(f"No se descontó la troleada de {usuario_id}: {e}")


planes = Planes()
