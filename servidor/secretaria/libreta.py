"""La libreta de la secretaria: fichas de clientes, recados, citas y minutos usados.

Dos implementaciones con la misma interfaz (igual que app/almacen.py):
- LibretaMemoria: pruebas y modo sin base de datos (fichas desde un JSON).
- LibretaSupabase: producción (proyecto de Supabase propio, tablas de supabase/003_secretaria.sql).

Cómo se entrega un recado (decisión de Héctor, 15-dic): por NOMBRE Y APELLIDO.
La secretaria siempre pregunta nombre y apellido; si coinciden con el recado, lo entrega,
llame del número que llame. Para un recado delicado el profesional puede agregar una clave
("recado Carmen Suárez clave gato: ..."): entonces además se pide la clave.
"""

from __future__ import annotations

import json
import re
import unicodedata
import uuid
from dataclasses import asdict
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
from loguru import logger

from . import cifrado
from .modelos import Cita, Ficha, LlamadaDia, Recado, Tarea

LIMA = ZoneInfo("America/Lima")
PALABRAS_VACIAS = {"senor", "senora", "senorita", "sr", "sra", "srta", "don", "dona", "doctor", "doctora",
                   "dr", "dra", "ingeniero", "ing", "la", "el", "de", "del"}


def ahora() -> datetime:
    return datetime.now(LIMA)


def _palabras(texto: str) -> set[str]:
    t = unicodedata.normalize("NFKD", (texto or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return {p for p in "".join(c if c.isalnum() else " " for c in t).split() if p not in PALABRAS_VACIAS}


def _sin_parentesis(texto: str) -> str:
    return re.sub(r"\([^)]*\)", " ", texto or "")


def palabras_de_nombre(texto: str) -> set[str]:
    return _palabras(_sin_parentesis(texto))


def nombre_completo(texto: str) -> bool:
    """'Juan' no basta; 'Juan García' sí (nombre y al menos un apellido)."""
    return len(palabras_de_nombre(texto)) >= 2


def mismo_nombre_completo(guardado: str, dicho: str) -> bool:
    """El recado es para 'Juan García': vale 'Juan García' o 'Juan Carlos García López', no 'Juan Pérez'."""
    g = palabras_de_nombre(guardado)
    return bool(g) and g <= palabras_de_nombre(dicho)


def mismo_nombre(a: str, b: str) -> bool:
    """'señora Carmen' ≈ 'Carmen Ríos' (comparten una palabra que no es un título)."""
    return bool(_palabras(a) & _palabras(b))


def clave_correcta(dicha: str, esperada: str) -> bool:
    # Una clave hecha solo de palabras vacías («de la») no vale: calzaría con el silencio.
    return bool(_palabras(esperada)) and _palabras(dicha) == _palabras(esperada)


def vencida(t: Tarea, ahora: datetime) -> bool:
    """Con hora: pasó la hora. Sin hora: pasó el día."""
    m = t.momento()
    return (m is not None and ahora > m) or (m is None and ahora.date() > t.fecha)


def vigente(r: Recado, momento: datetime | None = None) -> bool:
    return r.pendiente and (r.vence is None or r.vence > (momento or ahora()))


def mes(momento: datetime | None = None) -> str:
    return (momento or ahora()).strftime("%Y-%m")


class BaseNoDisponible(RuntimeError):
    """La base no contestó. Donde confundir «no hay» con «no sé» sería inseguro (sesiones, borrar cuenta)."""


class LibretaMemoria:
    def __init__(self, fichas: list[Ficha] | None = None, guardar_en: str = ""):
        self.fichas: dict[str, Ficha] = {f.cliente_id: f for f in (fichas or [])}
        self.guardar_en = guardar_en   # sin base de datos: las fichas se guardan en este JSON (sobreviven reinicios)
        self._recados: dict[str, Recado] = {}
        self.citas: list[Cita] = []
        self.segundos: dict[tuple[str, str], int] = {}
        self.tareas: list[Tarea] = []
        self.extra: dict[tuple[str, str], int] = {}
        self.llamadas: list[LlamadaDia] = []
        self.vendedores: dict = {}
        self.bajas: dict[str, dict] = {}   # DNI de cuentas borradas → datos_de_baja (en la base, solo su huella)
        self.devoluciones_baja: dict[str, dict] = {}
        self.yapeos: list = []
        self.cobros: list = []
        self.movimientos: list = []
        self.pagos: list[tuple[str, str, float, datetime, str]] = []   # (cliente, plan, monto, fecha, operación)

    @classmethod
    def desde_json(cls, ruta: str, guardar_en: str = "") -> "LibretaMemoria":
        """Carga las fichas guardadas (si hay) y si no, las de ejemplo/prueba."""
        for r in ([guardar_en] if guardar_en else []) + [ruta]:
            try:
                with open(r, encoding="utf-8") as f:
                    campos = Ficha.__dataclass_fields__
                    fichas = [Ficha(**{k: v for k, v in d.items() if k in campos}) for d in json.load(f)]
                logger.info(f"Secretaria: {len(fichas)} fichas cargadas de {r}")
                return cls(fichas, guardar_en)
            except FileNotFoundError:
                continue
        logger.warning(f"Secretaria: no existe {ruta}; sin clientes cargados")
        return cls(guardar_en=guardar_en)

    def _guardar_archivo(self):
        if not self.guardar_en:
            return
        import os
        tmp = self.guardar_en + ".tmp"
        try:
            # 0600: aquí van datos de clientes sin cifrar (solo ensayos; con clientes de verdad se usa la base)
            with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
                json.dump([asdict(x) for x in self.fichas.values()], f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.guardar_en)
        except OSError as e:
            logger.error(f"Secretaria: no pude guardar las fichas en {self.guardar_en}: {e}")

    # ---------- fichas ----------
    async def ficha(self, cliente_id: str | None) -> Ficha | None:
        return self.fichas.get(cliente_id or "")

    async def guardar_ficha(self, ficha: Ficha):
        self.fichas[ficha.cliente_id] = ficha
        self._guardar_archivo()

    async def todas_las_fichas(self) -> list[Ficha]:
        return list(self.fichas.values())

    # ---------- tareas del profesional ----------
    async def crear_tarea(self, t: Tarea) -> Tarea:
        t.id = t.id or uuid.uuid4().hex[:10]
        self.tareas.append(t)
        return t

    async def tareas_entre(self, cliente_id: str, desde: date, hasta: date) -> list[Tarea]:
        return sorted((t for t in self.tareas if t.cliente_id == cliente_id and not t.hecha
                       and desde <= t.fecha <= hasta), key=lambda t: t.fecha)

    async def guardar_tarea(self, t: Tarea):
        pass  # en memoria la tarea ya es el mismo objeto

    async def borrar_tareas_vencidas(self, cliente_id: str, ahora: datetime) -> int:
        """Lo que ya debió hacerse sale de la cola (Héctor: pasada la hora, se borra)."""
        n = 0
        for t in self.tareas:
            if t.cliente_id == cliente_id and not t.hecha and vencida(t, ahora):
                t.hecha, n = True, n + 1
        return n

    async def marcar_tareas_hechas(self, cliente_id: str, nombre: str) -> int:
        n = 0
        for t in self.tareas:
            if t.cliente_id == cliente_id and not t.hecha and (mismo_nombre(t.contacto, nombre) or mismo_nombre(t.texto, nombre)):
                t.hecha, n = True, n + 1
        return n

    # ---------- registro del día ----------
    async def registrar_llamada(self, ll: LlamadaDia):
        self.llamadas.append(ll)

    async def llamadas_del_dia(self, cliente_id: str, dia: date) -> list[LlamadaDia]:
        return sorted((x for x in self.llamadas if x.cliente_id == cliente_id and x.hora.date() == dia),
                      key=lambda x: x.hora)

    # ---------- recados ----------
    async def crear_recado(self, r: Recado) -> Recado:
        r.id = r.id or uuid.uuid4().hex[:10]
        r.creado = r.creado or ahora()
        self._recados[r.id] = r
        return r

    async def recados(self, cliente_id: str, solo_pendientes: bool = True) -> list[Recado]:
        return [r for r in self._recados.values()
                if r.cliente_id == cliente_id and (vigente(r) or not solo_pendientes)]

    async def recados_para_numero(self, cliente_id: str, numero: str) -> list[Recado]:
        if not numero:
            return []
        return [r for r in await self.recados(cliente_id) if r.para_numero == numero]

    async def recados_por_nombre(self, cliente_id: str, nombre: str) -> list[Recado]:
        return [r for r in await self.recados(cliente_id) if mismo_nombre_completo(r.para_nombre, nombre)]

    async def marcar_entregado(self, recado_id: str) -> Recado | None:
        r = self._recados.get(recado_id)
        if r and r.pendiente:
            r.entregado = ahora()
            return r
        return None

    async def borrar_recado(self, cliente_id: str, recado_id: str) -> bool:
        r = self._recados.get(recado_id)
        if r and r.cliente_id == cliente_id:
            del self._recados[recado_id]
            return True
        return False

    # ---------- citas ----------
    async def citas_entre(self, cliente_id: str, desde: datetime, hasta: datetime) -> list[Cita]:
        return [c for c in self.citas if c.cliente_id == cliente_id and c.inicio < hasta and c.fin > desde]

    async def guardar_cita(self, c: Cita) -> Cita:
        c.id = c.id or uuid.uuid4().hex[:10]
        self.citas.append(c)
        return c

    async def borrar_cita(self, cliente_id: str, cita_id: str) -> bool:
        antes = len(self.citas)
        self.citas = [c for c in self.citas if not (c.cliente_id == cliente_id and c.id == cita_id)]
        return len(self.citas) < antes

    # ---------- minutos ----------
    async def segundos_usados(self, cliente_id: str, en_mes: str | None = None) -> int:
        return self.segundos.get((cliente_id, en_mes or mes()), 0)

    async def sumar_segundos(self, cliente_id: str, segundos: int, en_mes: str | None = None) -> int:
        k = (cliente_id, en_mes or mes())
        self.segundos[k] = self.segundos.get(k, 0) + max(0, int(segundos))
        return self.segundos[k]

    async def segundos_extra(self, cliente_id: str, en_mes: str | None = None) -> int:
        return self.extra.get((cliente_id, en_mes or mes()), 0)

    async def sumar_recarga(self, cliente_id: str, segundos: int, en_mes: str | None = None) -> int:
        k = (cliente_id, en_mes or mes())
        self.extra[k] = self.extra.get(k, 0) + max(0, int(segundos))
        return self.extra[k]

    async def llamadas_del_mes(self, cliente_id: str, en_mes: str | None = None) -> list[LlamadaDia]:
        m = en_mes or mes()
        return [x for x in self.llamadas if x.cliente_id == cliente_id and x.hora.strftime("%Y-%m") == m]

    async def llamadas_desde(self, cliente_id: str, desde: datetime) -> list[LlamadaDia]:
        return [x for x in self.llamadas if x.cliente_id == cliente_id and x.hora >= desde]

    # ---------- vendedores y pagos (comisiones.py) ----------
    async def guardar_vendedor(self, v):
        self.vendedores[v.codigo] = v

    async def vendedor(self, codigo: str):
        return self.vendedores.get(codigo)

    async def todos_los_vendedores(self) -> list:
        return list(self.vendedores.values())

    async def pagos_vip(self, cliente_id: str) -> int:
        from .comisiones import es_plan_vip
        return sum(1 for c, plan, *_ in self.pagos if c == cliente_id and es_plan_vip(plan))

    async def pago_existe(self, operacion: str) -> bool:
        return any(p[4] == operacion for p in self.pagos)

    async def registrar_pago(self, cliente_id, plan, monto, fecha, movimientos, operacion="",
                             inscripcion=0.0) -> bool:
        if operacion and any(p[4] == operacion for p in self.pagos):
            return False
        self.pagos.append((cliente_id, plan, monto, fecha, operacion, inscripcion))
        for m in movimientos:
            m.id = m.id or uuid.uuid4().hex[:10]
        self.movimientos += movimientos
        return True

    async def registrar_movimientos(self, movimientos: list):
        for m in movimientos:
            m.id = m.id or uuid.uuid4().hex[:10]
        self.movimientos += movimientos

    async def anular_comisiones(self, cliente_id: str) -> int:
        """Se le devolvió el dinero al cliente: se borran las comisiones de esa venta aún no pagadas."""
        antes = len(self.movimientos)
        self.movimientos = [m for m in self.movimientos if m.cliente_id != cliente_id or m.pagada]
        return antes - len(self.movimientos)

    async def marcar_comisiones_pagadas(self, codigo: str, hoy) -> tuple[int, float]:
        from .comisiones import cancelados, por_pagar
        movs = [m for m in self.movimientos if m.codigo == codigo]
        listos = por_pagar(movs, hoy, await cancelados(self, movs))
        for m in listos:
            m.pagada = True
        return len(listos), round(sum(m.monto for m in listos), 2)

    async def guardar_cobro(self, c):
        self.cobros.append(c)

    async def cobro_pendiente(self, cliente_id: str, monto: float):
        return next((c for c in reversed(self.cobros) if c.cliente_id == cliente_id and not c.pagado
                     and abs(c.monto - monto) < 0.01), None)

    async def marcar_cobro_pagado(self, c):
        c.pagado = True

    async def cobro_reciente(self, cliente_id: str):
        return next((c for c in reversed(self.cobros) if c.cliente_id == cliente_id and not c.pagado), None)

    async def guardar_yapeo(self, y) -> bool:
        """False si ese aviso ya estaba (el reenviador a veces manda dos veces)."""
        if any(x.id == y.id for x in self.yapeos):
            return False
        self.yapeos.append(y)
        return True

    async def yapeos_pendientes(self, origen: str) -> list:
        return [y for y in self.yapeos if y.origen == origen and not y.usado]

    async def marcar_yapeo_usado(self, y):
        y.usado = True

    async def ficha_por_dni(self, dni: str):
        return next((f for f in self.fichas.values() if f.dni and f.dni == dni), None)

    async def movimientos_de(self, codigo: str) -> list:
        return [m for m in self.movimientos if m.codigo == codigo]

    # ---------- seguridad: sesiones de la app, borrar cuenta, borrado automático ----------
    # En memoria las sesiones ya viven en Accesos (acceso_app.py); aquí no hay nada que guardar.
    async def guardar_sesion_app(self, huella: str, s) -> None:
        pass

    async def sesion_app(self, huella: str):
        return None

    async def sesiones_app(self, cliente_id: str) -> list:
        return []

    async def borrar_sesion_app(self, huella: str) -> None:
        pass

    async def borrar_sesiones_app(self, cliente_id: str) -> int:
        return 0

    async def baja_de_dni(self, dni: str) -> dict | None:
        """Lo que se recuerda de quien borró su cuenta (ver datos_de_baja). None si ese DNI nunca se fue."""
        return self.bajas.get(dni) if dni else None

    async def borrar_cliente(self, cliente_id: str) -> bool:
        """Borra todo lo del cliente. Los pagos quedan sin su nombre (contabilidad)."""
        f = self.fichas.pop(cliente_id, None)
        if not f:
            return False
        baja = "baja-" + uuid.uuid4().hex
        from .activacion import devolucion_pendiente
        if monto := devolucion_pendiente(f):
            self.devoluciones_baja[baja] = {"cliente_id": baja, "nombre": "(borró su cuenta)", "celular": f.movil,
                                            "monto": monto, "desde": f.desafiliacion.get("fecha", ""), "motivo": ""}
        if f.dni:
            self.bajas[f.dni] = datos_de_baja(f)
        self._recados = {k: r for k, r in self._recados.items() if r.cliente_id != cliente_id}
        for lista in ("citas", "tareas", "llamadas", "cobros"):
            setattr(self, lista, [x for x in getattr(self, lista) if x.cliente_id != cliente_id])
        for d in (self.segundos, self.extra):
            for k in [k for k in d if k[0] == cliente_id]:
                del d[k]
        self.yapeos = [y for y in self.yapeos if not (y.origen == "captura" and f.movil and y.celular == f.movil)]
        self.pagos = [(baja, *p[1:]) if p[0] == cliente_id else p for p in self.pagos]
        for m in self.movimientos:
            if m.cliente_id == cliente_id:
                m.cliente_id, m.negocio = baja, ""
        for otra in self.fichas.values():
            if otra.referido_por == cliente_id:
                otra.referido_por = ""
        self._guardar_archivo()
        return True

    async def devoluciones_de_bajas(self) -> list[dict]:
        """A quién se le debe su dinero aunque ya borró su cuenta."""
        return list(self.devoluciones_baja.values())

    async def baja_devuelta(self, baja: str, operacion: str) -> dict | None:
        """Ya se le yapeó: recién ahí se olvida su celular. None si no debía nada."""
        d = self.devoluciones_baja.pop(baja, None)
        if d:
            await self.registrar_pago(baja, "devolucion", -d["monto"], ahora(), [], f"dev-{baja}")
        return d

    async def limpiar(self, dias_recados: int, dias_historia: int, dias_yapes: int) -> None:
        t = ahora()
        r_, h_, y_ = (t - timedelta(days=d) for d in (dias_recados, dias_historia, dias_yapes))
        self._recados = {k: r for k, r in self._recados.items()
                         if not ((r.entregado and r.entregado < r_) or (r.vence and r.vence < r_))}
        self.llamadas = [x for x in self.llamadas if x.hora >= h_]
        self.citas = [c for c in self.citas if c.fin >= h_]
        self.tareas = [x for x in self.tareas if not (x.hecha and x.fecha < h_.date())]
        self.yapeos = [y for y in self.yapeos if not (y.usado and y.fecha and y.fecha < y_)]


def datos_de_baja(f) -> dict:
    """Lo único que se recuerda de quien borró su cuenta, por si vuelve: que ya pagó su activación asistida, que ya usó sus
    7 días y si su vendedor todavía no ganó esa venta."""
    return {"inscripcion": f.inscripcion, "activada": f.activada,
            "venta": float((f.desafiliacion or {}).get("venta", 0))}


def _motivo(e: Exception) -> str:
    r = getattr(e, "response", None)
    return f"HTTP {r.status_code}" if r is not None else type(e).__name__


def _fecha(v):
    return datetime.fromisoformat(v) if isinstance(v, str) else v


def _a_json(obj) -> dict:
    return {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in asdict(obj).items()}


class LibretaSupabase:
    """Misma interfaz, contra las tablas secretaria_* (service key, solo en el servidor).

    Comparada método por método con LibretaMemoria contra PostgREST y Postgres locales (25-dic).
    """

    def __init__(self, url: str, key: str):
        self.base = url.rstrip("/") + "/rest/v1"
        self.c = httpx.AsyncClient(headers={"apikey": key, "Authorization": f"Bearer {key}"}, timeout=8.0)

    async def _get(self, tabla: str, **filtros) -> list[dict]:
        try:
            r = await self.c.get(f"{self.base}/{tabla}", params=cifrado.filtros(tabla, filtros))
            r.raise_for_status()
            return [cifrado.descifrar_fila(tabla, f) for f in r.json()]
        except Exception as e:
            # Solo el tipo: el texto del error trae la dirección con celulares, DNI o ids de clientes.
            logger.warning(f"Secretaria: no se pudo leer {tabla}: {_motivo(e)}")
            return []

    async def _post(self, tabla: str, datos: dict, upsert: bool = False) -> dict | None:
        pref = "return=representation" + (",resolution=merge-duplicates" if upsert else "")
        try:
            r = await self.c.post(f"{self.base}/{tabla}", json=cifrado.cifrar_fila(tabla, datos),
                                  headers={"Prefer": pref})
            r.raise_for_status()
            filas = r.json()
            return cifrado.descifrar_fila(tabla, filas[0]) if filas else None
        except Exception as e:
            logger.error(f"Secretaria: no se pudo escribir en {tabla}: {_motivo(e)}")
            return None

    async def ficha(self, cliente_id):
        filas = await self._get("secretaria_clientes", cliente_id=f"eq.{cliente_id}") if cliente_id else []
        return self._ficha(filas[0]) if filas else None

    @staticmethod
    def _ficha(fila: dict) -> Ficha:
        return Ficha(**{k: v for k, v in fila.items() if k in Ficha.__dataclass_fields__ and v is not None})

    async def guardar_ficha(self, ficha: Ficha):
        # Sin vendedor va NULL: la columna apunta a secretaria_vendedores y "" no existe ahí.
        datos = {**_a_json(ficha), "vendedor": ficha.vendedor or None}
        await self._post("secretaria_clientes", datos, upsert=True)

    async def todas_las_fichas(self):
        return [self._ficha(d) for d in await self._get("secretaria_clientes")]

    async def crear_tarea(self, t: Tarea):
        datos = _a_json(t)
        datos["fecha"] = t.fecha.isoformat()
        datos.pop("id", None)
        fila = await self._post("secretaria_tareas", datos)
        if fila:
            t.id = str(fila.get("id", ""))
        return t

    async def tareas_entre(self, cliente_id, desde, hasta):
        filas = await self._get("secretaria_tareas", cliente_id=f"eq.{cliente_id}", hecha="is.false",
                                fecha=f"gte.{desde.isoformat()}", order="fecha")
        return [Tarea(**{**{k: v for k, v in f.items() if k in Tarea.__dataclass_fields__},
                         "fecha": date.fromisoformat(f["fecha"]), "id": str(f["id"])})
                for f in filas if date.fromisoformat(f["fecha"]) <= hasta]

    async def guardar_tarea(self, t: Tarea):
        await self.c.patch(f"{self.base}/secretaria_tareas", params={"id": f"eq.{t.id}"},
                           json={"hecha": t.hecha, "avisado": t.avisado})

    async def borrar_tareas_vencidas(self, cliente_id, ahora):
        n = 0
        for t in await self.tareas_entre(cliente_id, date(2000, 1, 1), ahora.date()):
            if vencida(t, ahora):
                t.hecha = True
                await self.guardar_tarea(t)
                n += 1
        return n

    async def segundos_extra(self, cliente_id, en_mes=None):
        filas = await self._get("secretaria_uso", cliente_id=f"eq.{cliente_id}", mes=f"eq.{en_mes or mes()}")
        return int(filas[0].get("extra", 0)) if filas else 0

    async def sumar_recarga(self, cliente_id, segundos, en_mes=None):
        r = await self.c.post(f"{self.base}/rpc/secretaria_sumar_recarga",
                              json={"p_cliente": cliente_id, "p_mes": en_mes or mes(), "p_segundos": int(segundos)})
        return int(r.json() or 0) if r.is_success else 0

    async def llamadas_desde(self, cliente_id, desde):
        filas = await self._get("secretaria_llamadas", cliente_id=f"eq.{cliente_id}", order="hora",
                                hora=f"gte.{desde.isoformat()}")
        return [LlamadaDia(**{**{k: v for k, v in f.items() if k in LlamadaDia.__dataclass_fields__},
                              "hora": _fecha(f["hora"])}) for f in filas]

    async def llamadas_del_mes(self, cliente_id, en_mes=None):
        m = en_mes or mes()
        anio, mm = map(int, m.split("-"))
        sig = f"{anio + (mm == 12)}-{(mm % 12) + 1:02d}"
        filas = await self._get("secretaria_llamadas", cliente_id=f"eq.{cliente_id}", order="hora",
                                **{"and": f"(hora.gte.{m}-01T00:00:00-05:00,hora.lt.{sig}-01T00:00:00-05:00)"})
        return [LlamadaDia(**{**{k: v for k, v in f.items() if k in LlamadaDia.__dataclass_fields__},
                              "hora": _fecha(f["hora"])}) for f in filas]

    async def marcar_tareas_hechas(self, cliente_id, nombre):
        n = 0
        for t in await self.tareas_entre(cliente_id, date(2000, 1, 1), date(2100, 1, 1)):
            if mismo_nombre(t.contacto, nombre) or mismo_nombre(t.texto, nombre):
                r = await self.c.patch(f"{self.base}/secretaria_tareas", params={"id": f"eq.{t.id}"},
                                       json={"hecha": True})
                n += int(r.is_success)
        return n

    async def registrar_llamada(self, ll: LlamadaDia):
        await self._post("secretaria_llamadas", _a_json(ll))

    async def llamadas_del_dia(self, cliente_id, dia):
        sig = date.fromordinal(dia.toordinal() + 1)
        rango = f"(hora.gte.{dia.isoformat()}T00:00:00-05:00,hora.lt.{sig.isoformat()}T00:00:00-05:00)"
        filas = await self._get("secretaria_llamadas", cliente_id=f"eq.{cliente_id}", order="hora",
                                **{"and": rango})
        return [LlamadaDia(**{**{k: v for k, v in f.items() if k in LlamadaDia.__dataclass_fields__},
                              "hora": _fecha(f["hora"])}) for f in filas]

    def _recado(self, d: dict) -> Recado:
        d = {k: v for k, v in d.items() if k in Recado.__dataclass_fields__}
        for k in ("vence", "entregado", "creado"):
            d[k] = _fecha(d.get(k))
        return Recado(**d)

    async def crear_recado(self, r: Recado) -> Recado:
        r.id = r.id or uuid.uuid4().hex[:10]
        datos = _a_json(r)
        datos.pop("creado", None)
        fila = await self._post("secretaria_recados", datos)
        return self._recado(fila) if fila else r

    async def recados(self, cliente_id, solo_pendientes=True):
        filtros = {"cliente_id": f"eq.{cliente_id}", "order": "creado.desc"}
        if solo_pendientes:
            filtros["entregado"] = "is.null"
        return [r for r in map(self._recado, await self._get("secretaria_recados", **filtros))
                if vigente(r) or not solo_pendientes]

    async def recados_para_numero(self, cliente_id, numero):
        return [r for r in await self.recados(cliente_id) if numero and r.para_numero == numero]

    async def recados_por_nombre(self, cliente_id, nombre):
        return [r for r in await self.recados(cliente_id) if mismo_nombre_completo(r.para_nombre, nombre)]

    async def marcar_entregado(self, recado_id):
        try:
            r = await self.c.patch(f"{self.base}/secretaria_recados",
                                   params={"id": f"eq.{recado_id}", "entregado": "is.null"},
                                   json={"entregado": ahora().isoformat()},
                                   headers={"Prefer": "return=representation"})
            r.raise_for_status()
            filas = r.json()
            return self._recado(cifrado.descifrar_fila("secretaria_recados", filas[0])) if filas else None
        except Exception as e:
            logger.error(f"Secretaria: no se marcó el recado {recado_id}: {_motivo(e)}")
            return None

    async def borrar_recado(self, cliente_id, recado_id):
        try:
            r = await self.c.delete(f"{self.base}/secretaria_recados",
                                    params={"id": f"eq.{recado_id}", "cliente_id": f"eq.{cliente_id}"})
            return r.is_success
        except Exception:
            return False

    async def citas_entre(self, cliente_id, desde, hasta):
        filas = await self._get("secretaria_citas", cliente_id=f"eq.{cliente_id}",
                                inicio=f"lt.{hasta.isoformat()}", fin=f"gt.{desde.isoformat()}")
        return [Cita(**{**{k: v for k, v in f.items() if k in Cita.__dataclass_fields__},
                        "inicio": _fecha(f["inicio"]), "fin": _fecha(f["fin"])}) for f in filas]

    async def guardar_cita(self, c: Cita):
        datos = _a_json(c)
        datos.pop("id", None)
        fila = await self._post("secretaria_citas", datos)
        if fila:
            c.id = str(fila.get("id", ""))
        return c

    async def borrar_cita(self, cliente_id, cita_id):
        try:
            r = await self.c.delete(f"{self.base}/secretaria_citas",
                                    params={"id": f"eq.{cita_id}", "cliente_id": f"eq.{cliente_id}"})
            return r.is_success
        except Exception:
            return False

    async def segundos_usados(self, cliente_id, en_mes=None):
        filas = await self._get("secretaria_uso", cliente_id=f"eq.{cliente_id}", mes=f"eq.{en_mes or mes()}")
        return int(filas[0]["segundos"]) if filas else 0

    async def sumar_segundos(self, cliente_id, segundos, en_mes=None):
        try:
            r = await self.c.post(f"{self.base}/rpc/secretaria_sumar_segundos",
                                  json={"p_cliente": cliente_id, "p_mes": en_mes or mes(), "p_segundos": int(segundos)})
            r.raise_for_status()
            return int(r.json() or 0)
        except Exception as e:
            logger.error(f"Secretaria: no se sumaron minutos de {cliente_id}: {_motivo(e)}")
            return 0

    # ---------- vendedores y pagos (comisiones.py) ----------
    async def guardar_vendedor(self, v):
        await self._post("secretaria_vendedores", asdict(v), upsert=True)

    async def vendedor(self, codigo):
        from .comisiones import Vendedor
        filas = await self._get("secretaria_vendedores", codigo=f"eq.{codigo}")
        return Vendedor(**{k: v for k, v in filas[0].items() if k in Vendedor.__dataclass_fields__}) if filas else None

    async def todos_los_vendedores(self):
        from .comisiones import Vendedor
        return [Vendedor(**{k: v for k, v in f.items() if k in Vendedor.__dataclass_fields__})
                for f in await self._get("secretaria_vendedores", activo="is.true")]

    async def pagos_vip(self, cliente_id):
        from .comisiones import es_plan_vip
        return sum(1 for f in await self._get("secretaria_pagos", cliente_id=f"eq.{cliente_id}")
                   if es_plan_vip(f.get("plan", "")))

    async def pago_existe(self, operacion):
        return bool(await self._get("secretaria_pagos", operacion=f"eq.{operacion}"))

    async def registrar_pago(self, cliente_id, plan, monto, fecha, movimientos, operacion="",
                             inscripcion=0.0) -> bool:
        # «operacion» es UNIQUE en la base: si dos pedidos llegan a la vez, el segundo falla aquí
        # y no se pagan comisiones ni se activa nada dos veces.
        if await self._post("secretaria_pagos", {"cliente_id": cliente_id, "plan": plan, "monto": monto,
                                                 "fecha": fecha.isoformat(), "operacion": operacion or None,
                                                 "inscripcion": inscripcion}) is None:
            return False
        await self.registrar_movimientos(movimientos)
        return True

    async def anular_comisiones(self, cliente_id) -> int:
        r = await self.c.delete(f"{self.base}/secretaria_comisiones",
                                params={"cliente_id": f"eq.{cliente_id}", "pagada": "is.false"},
                                headers={"Prefer": "return=representation"})
        r.raise_for_status()
        return len(r.json())

    async def registrar_movimientos(self, movimientos):
        for m in movimientos:
            d = {**asdict(m), "fecha": m.fecha.isoformat(), "pagar_desde": m.pagar_desde.isoformat()}
            d.pop("id", None)
            await self._post("secretaria_comisiones", d)

    async def marcar_comisiones_pagadas(self, codigo, hoy):
        from .comisiones import cancelados, por_pagar
        movs = await self.movimientos_de(codigo)
        listos = por_pagar(movs, hoy, await cancelados(self, movs))
        for m in listos:
            await self.c.patch(f"{self.base}/secretaria_comisiones", params={"id": f"eq.{m.id}"},
                               json={"pagada": True})
        return len(listos), round(sum(m.monto for m in listos), 2)

    async def guardar_cobro(self, c):
        await self._post("secretaria_cobros", {**asdict(c), "creado": c.creado.isoformat()})

    async def cobro_pendiente(self, cliente_id, monto):
        from .cobro import Cobro
        filas = await self._get("secretaria_cobros", cliente_id=f"eq.{cliente_id}", pagado="is.false",
                                monto=f"eq.{monto:.2f}", order="creado.desc", limit="1")
        return Cobro(**{**{k: v for k, v in filas[0].items() if k in Cobro.__dataclass_fields__},
                        "monto": float(filas[0]["monto"]), "creado": _fecha(filas[0]["creado"])}) if filas else None

    async def cobro_reciente(self, cliente_id):
        from .cobro import Cobro
        filas = await self._get("secretaria_cobros", cliente_id=f"eq.{cliente_id}", pagado="is.false",
                                order="creado.desc", limit="1")
        return Cobro(**{**{k: v for k, v in filas[0].items() if k in Cobro.__dataclass_fields__},
                        "monto": float(filas[0]["monto"]), "creado": _fecha(filas[0]["creado"])}) if filas else None

    async def marcar_cobro_pagado(self, c):
        await self.c.patch(f"{self.base}/secretaria_cobros", params={"id": f"eq.{c.id}"}, json={"pagado": True})

    async def guardar_yapeo(self, y) -> bool:
        if await self._get("secretaria_yapeos", id=f"eq.{y.id}", select="id"):
            return False
        d = {**asdict(y), "fecha": y.fecha.isoformat() if y.fecha else None}
        return await self._post("secretaria_yapeos", d) is not None

    async def yapeos_pendientes(self, origen):
        from .yape import Yapeo
        return [Yapeo(**{**{k: v for k, v in f.items() if k in Yapeo.__dataclass_fields__},
                         "monto": float(f["monto"]), "fecha": _fecha(f["fecha"]) if f.get("fecha") else None})
                for f in await self._get("secretaria_yapeos", origen=f"eq.{origen}", usado="is.false")]

    async def marcar_yapeo_usado(self, y):
        await self.c.patch(f"{self.base}/secretaria_yapeos", params={"id": f"eq.{y.id}"}, json={"usado": True})

    async def ficha_por_dni(self, dni):
        filas = await self._get("secretaria_clientes", dni=f"eq.{dni}")
        return self._ficha(filas[0]) if filas else None

    async def movimientos_de(self, codigo):
        from .comisiones import Movimiento
        return [Movimiento(**{**{k: v for k, v in f.items() if k in Movimiento.__dataclass_fields__},
                              "fecha": _fecha(f["fecha"]), "monto": float(f["monto"]), "id": str(f["id"]),
                              "pagar_desde": date.fromisoformat(f["pagar_desde"])})
                for f in await self._get("secretaria_comisiones", codigo=f"eq.{codigo}", order="fecha")]


    # ---------- seguridad: sesiones de la app, borrar cuenta, borrado automático ----------
    async def _pedir(self, metodo: str, ruta: str, **kw):
        """Como _get/_post pero SIN tragarse el error: si la base falla, se sabe."""
        try:
            r = await self.c.request(metodo, f"{self.base}/{ruta}", **kw)
            r.raise_for_status()
            return r
        except httpx.HTTPError as e:
            logger.error(f"Secretaria: falló {ruta}: {_motivo(e)}")
            raise BaseNoDisponible(ruta) from e

    def _sesion_app(self, d: dict):
        from .acceso_app import Sesion
        return Sesion(d["cliente_id"], d["celular"], d["equipo"], _fecha(d["vence"]))

    async def guardar_sesion_app(self, huella, s):
        await self._pedir("POST", "secretaria_sesiones", headers={"Prefer": "return=minimal"}, json={
            "huella": huella, "cliente_id": s.cliente_id, "celular": s.celular, "equipo": s.equipo,
            "vence": s.vence.isoformat()})

    async def sesion_app(self, huella):
        r = await self._pedir("GET", "secretaria_sesiones", params={
            "huella": f"eq.{huella}", "vence": f"gt.{ahora().isoformat()}"})
        filas = r.json()
        return self._sesion_app(filas[0]) if filas else None

    async def sesiones_app(self, cliente_id):
        r = await self._pedir("GET", "secretaria_sesiones", params={
            "cliente_id": f"eq.{cliente_id}", "vence": f"gt.{ahora().isoformat()}"})
        return [(d["huella"], self._sesion_app(d)) for d in r.json()]

    async def borrar_sesion_app(self, huella):
        await self._pedir("DELETE", "secretaria_sesiones", params={"huella": f"eq.{huella}"})

    async def borrar_sesiones_app(self, cliente_id):
        r = await self._pedir("DELETE", "secretaria_sesiones", params={"cliente_id": f"eq.{cliente_id}"},
                              headers={"Prefer": "return=representation"})
        return len(r.json())

    async def baja_de_dni(self, dni):
        h = cifrado.huella(dni)
        filas = (await self._pedir("GET", "secretaria_bajas", params={
            "dni_huella": f"eq.{h}", "select": "inscripcion,activada,venta", "order": "creado.desc",
            "limit": "1"})).json() if h else []
        return {**filas[0], "venta": float(filas[0]["venta"])} if filas else None

    async def borrar_cliente(self, cliente_id):
        return bool((await self._pedir("POST", "rpc/secretaria_borrar_cliente", json={"p_cliente": cliente_id})).json())

    async def devoluciones_de_bajas(self):
        r = await self._pedir("GET", "secretaria_bajas", params={"devolucion": "gt.0", "devuelto": "is.null"})
        return [{"cliente_id": d["id"], "nombre": "(borró su cuenta)", "celular": d["celular"],
                 "monto": float(d["devolucion"]), "desde": d["creado"], "motivo": ""} for d in r.json()]

    async def baja_devuelta(self, baja, operacion):
        """El filtro «devuelto is null» hace que dos toques seguidos no la marquen dos veces."""
        pendiente = next((d for d in await self.devoluciones_de_bajas() if d["cliente_id"] == baja), None)
        if not pendiente:
            return None
        # Sale de la caja con signo menos. La operación es la de esta baja: si algo falla y se reintenta, no se repite.
        await self.registrar_pago(baja, "devolucion", -pendiente["monto"], ahora(), [], f"dev-{baja}")
        r = await self._pedir("PATCH", "secretaria_bajas", params={"id": f"eq.{baja}", "devuelto": "is.null"},
                              headers={"Prefer": "return=representation"},
                              json={"devuelto": ahora().isoformat(), "operacion": operacion, "celular": ""})
        return pendiente if r.json() else None

    async def limpiar(self, dias_recados, dias_historia, dias_yapes):
        await self._pedir("POST", "rpc/secretaria_limpiar", json={
            "p_recados": dias_recados, "p_historia": dias_historia, "p_yapes": dias_yapes})


def crear_libreta(url: str, key: str, ruta_fichas: str, guardar_en: str = ""):
    if url and key:
        return LibretaSupabase(url, key)
    if not guardar_en:
        logger.warning("Sin SECRETARIA_SUPABASE_URL/KEY ni archivo: la libreta se pierde al reiniciar.")
    return LibretaMemoria.desde_json(ruta_fichas, guardar_en)
