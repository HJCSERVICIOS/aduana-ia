"""Venta de Aduana IA en la calle: vendedor, pago, código de activación, garantía de 7 días.

Reglas de Héctor (25-dic-2026), las mismas que en Secretaria VIP pero en un negocio aparte:

- El vendedor entra con su código y su clave a /vendedor y muestra la demo.
- El cliente paga primero su mes más la «activación asistida» (S/ 20, una sola vez por persona,
  26-dic-2026), en un solo Yape. SOLO un pago confirmado crea el código de activación.
- El código (ABCD-EFGH) va al WhatsApp del cliente, sirve una vez y está atado a su celular.
  El vendedor no lo ve. Pedir uno nuevo anula el anterior.
- Los 7 días de prueba corren desde que ACTIVA; después vienen los 30 días pagados.
- Si se desafilia en esos 7 días se apaga el plan y se le devuelve su mes; la activación
  asistida no. Una vez por persona.
- En esos 7 días tiene además una troleada en vivo gratis por día, que no se acumula.
- El vendedor gana S/ 15 por cada cliente nuevo que se queda (se le paga pasados los 7 días) y S/ 1 cada
  vez que ese cliente renueva, aunque la renovación la registre otro.
- Después de los 7 días, desafiliarse solo evita que se renueve.

Aquí nadie mueve plata: la devolución queda «pendiente» y Héctor la paga y la marca.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import secrets
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import httpx

from .almacen import normalizar
from .config import config
from .planes import PLANES, VERSION_REGLAS, PlanInvalido, normalizar_operacion, planes
from .portero import LIMA

DIAS_PAGADOS = 30
ACTIVACION_ASISTIDA = 20.00             # se suma al primer mes de cualquier plan. Así se llama siempre: ni «descarga» ni «inscripción»
COMISION_NUEVO = 15.00                  # al vendedor, por cliente nuevo; se gana cuando ya no hay devolución
COMISION_RENOVACION = 1.00              # a quien trajo al cliente, por cada mes que renueva
DIAS_PRUEBA = 7                         # ya pagó: si se desafilia dentro de ellos, se le devuelve su mes
LETRAS = "ABCDEFGHJKMNPQRSTUVWXYZ"      # sin I, L, O
NUMEROS = "23456789"                    # sin 0, 1
SESION_S = 12 * 3600
INTENTOS = 5
BLOQUEO_S = 15 * 60
DIAS_POR_PAGAR = 3                      # una venta sin pagar deja de estorbar a los 3 días
VENTANA_YAPE = timedelta(hours=72)


class VentaInvalida(ValueError):
    """Lo que se pide no se puede; el mensaje se muestra tal cual."""

    def __init__(self, mensaje: str, codigo: int = 400):
        super().__init__(mensaje)
        self.codigo = codigo


# ---------- dónde se guarda ----------

LLAVES = {"vendedores": "codigo", "ventas": "id", "cuentas": "celular", "yapes": "id"}


class AlmacenVentas:
    """En memoria y, si se le da una ruta, también en un JSON que sobrevive al reinicio."""

    def __init__(self, ruta: str = ""):
        self.ruta = Path(ruta) if ruta else None
        self.datos: dict[str, dict] = {t: {} for t in LLAVES}
        if self.ruta and self.ruta.exists():
            self.datos |= json.loads(self.ruta.read_text(encoding="utf-8"))

    async def leer(self, tabla: str, llave: str) -> dict | None:
        f = self.datos[tabla].get(llave)
        return dict(f) if f else None

    async def buscar(self, tabla: str, **filtros) -> list[dict]:
        return [dict(f) for f in self.datos[tabla].values() if all(f.get(k) == v for k, v in filtros.items())]

    async def guardar(self, tabla: str, fila: dict):
        self.datos[tabla][fila[LLAVES[tabla]]] = dict(fila)
        if not self.ruta:
            return
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        temporal = self.ruta.with_suffix(".tmp")
        temporal.write_text(json.dumps(self.datos, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporal, self.ruta)


class AlmacenVentasSupabase:
    """Tablas aduana_* de supabase/011_aduana_ventas.sql, con la service key."""

    def __init__(self, url: str, key: str):
        self.base = url.rstrip("/") + "/rest/v1/aduana_"
        self.cliente = httpx.AsyncClient(
            headers={"apikey": key, "Authorization": f"Bearer {key}"}, timeout=5.0)

    async def leer(self, tabla: str, llave: str) -> dict | None:
        filas = await self.buscar(tabla, **{LLAVES[tabla]: llave})
        return filas[0] if filas else None

    async def buscar(self, tabla: str, **filtros) -> list[dict]:
        def valor(v):
            return str(v).lower() if isinstance(v, bool) else v
        r = await self.cliente.get(self.base + tabla, params={k: f"eq.{valor(v)}" for k, v in filtros.items()})
        r.raise_for_status()
        return r.json()

    async def guardar(self, tabla: str, fila: dict):
        r = await self.cliente.post(self.base + tabla, json=fila,
                                    headers={"Prefer": "resolution=merge-duplicates,return=minimal"})
        r.raise_for_status()


def crear_almacen_ventas(url: str, key: str, ruta: str):
    return AlmacenVentasSupabase(url, key) if url and key else AlmacenVentas(ruta)


# ---------- claves y códigos ----------

def _secreto() -> bytes:
    if not config.planes_token:
        raise VentaInvalida("Las ventas están apagadas: falta PLANES_TOKEN en la central.", 503)
    return hashlib.sha256(b"aduana-ventas|" + config.planes_token.encode()).digest()


def _huella(texto: str) -> str:
    return hmac.new(_secreto(), texto.encode(), hashlib.sha256).hexdigest()


def huella_clave(clave: str, sal: str | None = None) -> str:
    sal = sal or secrets.token_hex(16)
    h = hashlib.scrypt(clave.encode(), salt=bytes.fromhex(sal), n=2**14, r=8, p=1)
    return f"{sal}${h.hex()}"


_CLAVE_FALSA = huella_clave(secrets.token_hex(8))   # para tardar lo mismo si el vendedor no existe


def clave_correcta(clave: str, guardada: str) -> bool:
    return hmac.compare_digest(huella_clave(clave, guardada.split("$")[0]), guardada)


def nuevo_codigo() -> str:
    while True:
        c = "".join(secrets.choice(LETRAS + NUMEROS) for _ in range(8))
        if any(x in NUMEROS for x in c):
            return f"{c[:4]}-{c[4:]}"


def _limpio(codigo: str) -> str:
    return "".join(c for c in codigo.upper() if c.isalnum())


class Intentos:
    """5 fallos seguidos bloquean esa llave 15 minutos."""

    def __init__(self, reloj=time.monotonic):
        self.reloj = reloj
        self.fallos: dict[str, tuple[int, float]] = {}

    def revisar(self, llave: str):
        n, cuando = self.fallos.get(llave, (0, 0.0))
        if n and self.reloj() - cuando > BLOQUEO_S:
            del self.fallos[llave]
        elif n >= INTENTOS:
            raise VentaInvalida("Demasiados intentos. Espera 15 minutos y vuelve a probar.", 429)

    def fallo(self, llave: str):
        self.fallos[llave] = (self.fallos.get(llave, (0, 0.0))[0] + 1, self.reloj())

    def bien(self, llave: str):
        self.fallos.pop(llave, None)


# ---------- reglas ----------

def por_devolver(venta: dict) -> float:
    """El mes sí; la activación asistida no."""
    return round(venta["monto"] - venta.get("asistida", 0), 2)


def comision(venta: dict, ahora: datetime) -> str:
    """En qué va lo que gana el vendedor por esa venta: "espera", "ganada", "pagada" o "" (no hay)."""
    if not venta.get("comision") or venta["estado"] not in ("pagada", "activa"):
        return ""
    if venta.get("comision_pago"):
        return "pagada"
    desde = venta.get("comision_desde")
    return "ganada" if desde and ahora >= datetime.fromisoformat(desde) else "espera"


def _celular(texto: str) -> str:
    c = normalizar(texto)
    if len(c) != 9 or not c.startswith("9"):
        raise VentaInvalida("Escribe un celular de 9 números que empiece con 9.")
    return c


def _codigo_vendedor(texto: str) -> str:
    c = "".join(x for x in texto.upper() if x.isascii() and (x.isalnum() or x == "-"))
    if not 3 <= len(c) <= 20:
        raise VentaInvalida("El código del vendedor lleva de 3 a 20 letras o números.")
    return c


class Ventas:
    def __init__(self, almacen=None, planes_=None):
        self.almacen = almacen or AlmacenVentas()
        self.planes = planes_ or planes
        self.intentos = Intentos()
        self.candado = asyncio.Lock()   # un pago, una activación o una baja a la vez

    # ----- vendedores -----
    async def guardar_vendedor(self, codigo: str, nombre: str, clave: str = "", celular: str = "",
                               activo: bool = True) -> dict:
        codigo = _codigo_vendedor(codigo)
        v = await self.almacen.leer("vendedores", codigo) or {"codigo": codigo, "clave": ""}
        if clave:
            if len(clave) < 6:
                raise VentaInvalida("La clave debe tener al menos 6 letras o números.")
            v["clave"] = huella_clave(clave)
        if not v["clave"]:
            raise VentaInvalida("Ponle una clave al vendedor.")
        v |= {"nombre": nombre.strip() or codigo, "celular": normalizar(celular), "activo": activo}
        await self.almacen.guardar("vendedores", v)
        self.intentos.bien("v|" + codigo)
        return {k: v[k] for k in ("codigo", "nombre", "celular", "activo")}

    async def entrar(self, codigo: str, clave: str) -> dict:
        _secreto()
        codigo = _codigo_vendedor(codigo)
        self.intentos.revisar("v|" + codigo)
        v = await self.almacen.leer("vendedores", codigo)
        bien = clave_correcta(clave, v["clave"] if v else _CLAVE_FALSA)
        if not (v and v["activo"] and bien):
            self.intentos.fallo("v|" + codigo)
            raise VentaInvalida("Código o clave incorrectos.", 401)
        self.intentos.bien("v|" + codigo)
        base = f"{codigo}|{int(time.time()) + SESION_S}"
        return {"sesion": f"{base}|{_huella(base + v['clave'])}", "nombre": v["nombre"], "codigo": codigo}

    async def vendedor_de(self, sesion: str | None) -> dict:
        """Quién es el dueño de la sesión. Cambiarle la clave o desactivarlo la cierra."""
        partes = (sesion or "").split("|")
        if len(partes) == 3 and partes[1].isdigit() and int(partes[1]) > time.time():
            v = await self.almacen.leer("vendedores", partes[0])
            if v and v["activo"] and hmac.compare_digest(
                    _huella(f"{partes[0]}|{partes[1]}{v['clave']}").encode(), partes[2].encode()):
                return v
        raise VentaInvalida("Tu sesión terminó. Entra otra vez con tu clave.", 401)

    # ----- venta -----
    async def registrar(self, vendedor: str, nombre: str, celular: str, plan: str, acepta: bool,
                        ahora: datetime | None = None) -> dict:
        ahora = ahora or datetime.now(LIMA)
        celular = _celular(celular)
        if len(nombre.strip()) < 3:
            raise VentaInvalida("Escribe el nombre del cliente.")
        if plan not in PLANES:
            raise VentaInvalida("Elige Básico, Plus o Full.")
        if not acepta:
            raise VentaInvalida("El cliente debe leer y aceptar los términos antes de pagar.")
        async with self.candado:
            vencidas = []
            for v in await self.almacen.buscar("ventas", celular=celular):
                if v["estado"] == "pagada":
                    raise VentaInvalida("Ese celular ya pagó y le falta activar. Que use el código de su WhatsApp.")
                if v["estado"] == "por_pagar":
                    if ahora - datetime.fromisoformat(v["creada"]) < timedelta(days=DIAS_POR_PAGAR):
                        raise VentaInvalida("Ese celular ya tiene una venta por pagar.")
                    vencidas.append(v)
            for v in vencidas:   # dos ventas abiertas le cobrarían dos veces la activación asistida
                await self.almacen.guardar("ventas", v | {"estado": "anulada", "cerrada_en": ahora.isoformat()})
            cuenta = await self.almacen.leer("cuentas", celular)
            asistida = 0.0 if cuenta and cuenta.get("asistida") else ACTIVACION_ASISTIDA
            venta = {"id": uuid.uuid4().hex, "vendedor": vendedor, "nombre": nombre.strip()[:80], "celular": celular,
                     "plan": plan, "monto": round(PLANES[plan].precio + asistida, 2), "asistida": asistida, "estado": "por_pagar", "creada": ahora.isoformat(),
                     "acepta_version": VERSION_REGLAS, "operacion": None, "pagada_en": None, "activada_en": None,
                     "cerrada_en": None, "codigo_yape": "", "intentos_yape": 0, "devolucion_operacion": None,
                     "comision": 0.0, "comision_de": "", "comision_desde": None, "comision_pago": ""}
            await self.almacen.guardar("ventas", venta)
        return venta

    async def _venta(self, venta_id: str, vendedor: str | None = None) -> dict:
        v = await self.almacen.leer("ventas", venta_id)
        if not v or (vendedor is not None and v["vendedor"] != vendedor):
            raise VentaInvalida("No encuentro esa venta.", 404)
        return v

    # ----- pago -----
    async def confirmar_pago(self, venta_id: str, operacion: str, monto: float,
                             ahora: datetime | None = None) -> tuple[dict, str]:
        """Pago visto en la cuenta. Devuelve la venta y el código de activación ("" si era una renovación)."""
        async with self.candado:
            return await self._pagar(await self._venta(venta_id), operacion, monto, ahora or datetime.now(LIMA))

    async def _pagar(self, venta: dict, operacion: str, monto: float, ahora: datetime) -> tuple[dict, str]:
        if venta["estado"] != "por_pagar":
            raise VentaInvalida("Esa venta ya no está por pagar.")
        try:
            operacion = normalizar_operacion(operacion)
        except PlanInvalido:
            raise VentaInvalida("Escribe el número de operación completo, sin espacios.")
        if not monto + 0.001 >= venta["monto"]:   # así un NaN tampoco pasa
            raise VentaInvalida(f"Faltan S/ {venta['monto'] - monto:.2f}: son S/ {venta['monto']:.2f}.")
        if await self.almacen.buscar("ventas", operacion=operacion) or \
                await self.planes.almacen.dueno_del_pago(operacion):
            raise VentaInvalida("Ese número de operación ya se usó.")
        venta |= {"estado": "pagada", "operacion": operacion, "pagada_en": ahora.isoformat()}
        cuenta = await self.almacen.leer("cuentas", venta["celular"]) or {
            "celular": venta["celular"], "usuario_id": self._usuario_nuevo(venta["celular"]), "venta": "",
            "codigo_huella": "", "token_huella": "", "garantia_hasta": None, "garantia_usada": False,
            "renueva": True, "asistida": False}
        if venta.get("asistida"):
            cuenta["asistida"] = True
        # Con un mes anterior que no se devolvió, esto es una renovación y gana quien trajo al cliente.
        previas = await self.almacen.buscar("ventas", celular=venta["celular"], estado="activa")
        trajo = min(previas, key=lambda v: v["creada"]) if previas else None
        venta |= {"comision": COMISION_RENOVACION if trajo else COMISION_NUEVO,
                  "comision_de": (trajo.get("comision_de") or trajo["vendedor"]) if trajo else venta["vendedor"]}
        s = await self.planes.almacen.leer(cuenta["usuario_id"])
        if cuenta["token_huella"] and s.activo(ahora):
            # Renovación: su app ya está activa, el mes nuevo se suma al final.
            vence = datetime.fromisoformat(s.vence) + timedelta(days=DIAS_PAGADOS)
            await self._encender(cuenta, venta, vence, ahora)
            venta |= {"estado": "activa", "activada_en": ahora.isoformat(),
                      "comision_desde": self._sin_devolucion(cuenta, ahora)}
            await self.almacen.guardar("ventas", venta)
            await self.almacen.guardar("cuentas", cuenta | {"venta": venta["id"], "renueva": True})
            return venta, ""
        codigo = nuevo_codigo()
        await self.almacen.guardar("ventas", venta)
        await self.almacen.guardar("cuentas", cuenta | {
            "venta": venta["id"], "codigo_huella": _huella(venta["celular"] + _limpio(codigo)), "renueva": True})
        return venta, codigo

    @staticmethod
    def _sin_devolucion(cuenta: dict, ahora: datetime) -> str:
        """Desde cuándo ese pago ya no se puede devolver."""
        hasta = cuenta["garantia_hasta"]
        return max(ahora, datetime.fromisoformat(hasta)).isoformat() if hasta else ahora.isoformat()

    async def _encender(self, cuenta: dict, venta: dict, vence: datetime, ahora: datetime):
        try:
            await self.planes.activar(cuenta["usuario_id"], venta["plan"], vence, venta["operacion"],
                                      venta["monto"], ahora)
        except PlanInvalido as e:
            raise VentaInvalida(str(e))

    @staticmethod
    def _usuario_nuevo(celular: str) -> str:
        # La línea de prueba de Héctor conserva su usuario de siempre.
        es_titular = config.telefono_titular and normalizar(config.telefono_titular) == celular
        return config.titular_id if es_titular else "cli-" + celular

    async def codigo_nuevo(self, venta_id: str) -> tuple[dict, str]:
        """El cliente perdió su código o cambió de teléfono. El anterior deja de servir."""
        async with self.candado:
            venta = await self._venta(venta_id)
            cuenta = await self.almacen.leer("cuentas", venta["celular"])
            if venta["estado"] not in ("pagada", "activa") or not cuenta or cuenta["venta"] != venta_id:
                raise VentaInvalida("Solo se da un código a quien ya pagó.")
            codigo = nuevo_codigo()
            await self.almacen.guardar("cuentas", cuenta | {
                "codigo_huella": _huella(venta["celular"] + _limpio(codigo))})
            self.intentos.bien("c|" + venta["celular"])
            return venta, codigo

    # ----- Yape: el aviso del celular de cobro + los 3 números que ve el cliente -----
    async def declarar_yape(self, venta_id: str, vendedor: str, codigo: str,
                            ahora: datetime | None = None) -> tuple[dict, str]:
        """El vendedor escribe el código de seguridad (3 números) que Yape le muestra al cliente."""
        if len(codigo) != 3 or not (codigo.isascii() and codigo.isdigit()):
            raise VentaInvalida("Son los 3 números del código de seguridad que muestra Yape.")
        async with self.candado:
            venta = await self._venta(venta_id, vendedor)
            if venta["estado"] != "por_pagar":
                return venta, ""
            if venta["intentos_yape"] >= INTENTOS:   # nadie adivina el pago de otro probando números
                raise VentaInvalida("Demasiados intentos. Héctor debe confirmar este pago a mano.", 429)
            venta |= {"codigo_yape": codigo, "intentos_yape": venta["intentos_yape"] + 1}
            await self.almacen.guardar("ventas", venta)
            return await self._cruzar(venta, ahora or datetime.now(LIMA))

    async def llego_yape(self, aviso_id: str, monto: float, codigo: str, nombre: str,
                         ahora: datetime | None = None) -> tuple[dict, str] | None:
        """Aviso real de Yape. Si calza con una sola venta declarada, la confirma."""
        ahora = ahora or datetime.now(LIMA)
        async with self.candado:
            if await self.almacen.leer("yapes", aviso_id):
                return None
            await self.almacen.guardar("yapes", {"id": aviso_id, "monto": monto, "codigo": codigo, "nombre": nombre,
                                                 "fecha": ahora.isoformat(), "usado": False})
            if not codigo:
                return None
            posibles = await self.almacen.buscar("ventas", estado="por_pagar", codigo_yape=codigo)
            posibles = [v for v in posibles if abs(v["monto"] - monto) < 0.01]
            if len(posibles) != 1:
                return None
            venta, clave = await self._cruzar(posibles[0], ahora)
            return (venta, clave) if venta["estado"] != "por_pagar" else None

    async def _cruzar(self, venta: dict, ahora: datetime) -> tuple[dict, str]:
        creada = datetime.fromisoformat(venta["creada"])
        avisos = [y for y in await self.almacen.buscar("yapes", usado=False, codigo=venta["codigo_yape"])
                  if abs(y["monto"] - venta["monto"]) < 0.01
                  and creada <= datetime.fromisoformat(y["fecha"]) <= creada + VENTANA_YAPE]
        if len(avisos) != 1:   # ninguno todavía, o dos iguales: que lo mire una persona
            return venta, ""
        venta, codigo = await self._pagar(venta, "yape-" + avisos[0]["id"], avisos[0]["monto"], ahora)
        await self.almacen.guardar("yapes", avisos[0] | {"usado": True})
        return venta, codigo

    # ----- la app del cliente -----
    async def activar(self, celular: str, codigo: str, ahora: datetime | None = None) -> dict:
        ahora = ahora or datetime.now(LIMA)
        celular = _celular(celular)
        self.intentos.revisar("c|" + celular)
        async with self.candado:
            cuenta = await self.almacen.leer("cuentas", celular)
            huella = _huella(celular + _limpio(codigo))
            if not (cuenta and cuenta["codigo_huella"] and hmac.compare_digest(huella, cuenta["codigo_huella"])):
                self.intentos.fallo("c|" + celular)
                raise VentaInvalida("Ese código no corresponde a ese celular, o ya se usó.", 401)
            self.intentos.bien("c|" + celular)
            venta = await self._venta(cuenta["venta"])
            if venta["estado"] == "pagada":
                dias = DIAS_PAGADOS + (0 if cuenta["garantia_usada"] else DIAS_PRUEBA)
                await self._encender(cuenta, venta, ahora + timedelta(days=dias), ahora)
                if not cuenta["garantia_usada"]:
                    await self.planes.regalar(cuenta["usuario_id"], DIAS_PRUEBA, ahora)
                    cuenta |= {"garantia_usada": True,
                               "garantia_hasta": (ahora + timedelta(days=DIAS_PRUEBA)).isoformat()}
                await self.almacen.guardar("ventas", venta | {
                    "estado": "activa", "activada_en": ahora.isoformat(),
                    "comision_desde": self._sin_devolucion(cuenta, ahora)})
            elif venta["estado"] != "activa":
                raise VentaInvalida("Esa suscripción ya se cerró. Habla con tu vendedor.")
            token = "cli_" + secrets.token_urlsafe(32)   # uno nuevo saca al teléfono anterior
            await self.almacen.guardar("cuentas", cuenta | {
                "codigo_huella": "", "token_huella": hashlib.sha256(token.encode()).hexdigest()})
        return {"token": token, "celular": celular, "usuario_id": cuenta["usuario_id"]}

    async def cuenta_de(self, token: str) -> dict | None:
        if not token.startswith("cli_"):
            return None
        filas = await self.almacen.buscar("cuentas", token_huella=hashlib.sha256(token.encode()).hexdigest())
        return filas[0] if filas else None

    async def resumen(self, cuenta: dict, ahora: datetime | None = None) -> dict:
        """Lo que la app agrega a «Mi plan»."""
        ahora = ahora or datetime.now(LIMA)
        activas = await self.almacen.buscar("ventas", celular=cuenta["celular"], estado="activa")
        hasta = cuenta["garantia_hasta"]
        en_garantia = bool(activas and hasta and ahora <= datetime.fromisoformat(hasta))
        pendientes = await self.almacen.buscar("ventas", celular=cuenta["celular"], estado="devolucion")
        return {"activado": True, "renueva": cuenta["renueva"],
                "garantia_hasta": hasta if en_garantia else "",
                "devolucion": round(sum(por_devolver(v) for v in pendientes), 2)}

    async def desafiliar(self, cuenta: dict, ahora: datetime | None = None) -> dict:
        """Dentro de los 7 días: se apaga y se devuelve su mes. Después: sigue hasta que venza y no se renueva."""
        ahora = ahora or datetime.now(LIMA)
        async with self.candado:
            cuenta = await self.almacen.leer("cuentas", cuenta["celular"])
            devuelve = bool((await self.resumen(cuenta, ahora))["garantia_hasta"])
            if devuelve:
                activas = await self.almacen.buscar("ventas", celular=cuenta["celular"], estado="activa")
                for v in activas:   # un pago devuelto no vuelve a encender ningún plan
                    await self.planes.anular(v["operacion"], ahora)
                await self.planes.apagar(cuenta["usuario_id"])
                for v in activas:
                    await self.almacen.guardar("ventas", v | {"estado": "devolucion", "cerrada_en": ahora.isoformat()})
                cuenta["garantia_hasta"] = None   # si vuelve a pagar, ya no tiene otra prueba
            else:   # al vendedor solo se le paga por quien no canceló: pierde lo que aún no cobró
                for v in await self.almacen.buscar("ventas", celular=cuenta["celular"], estado="activa"):
                    if v.get("comision") and not v.get("comision_pago"):
                        await self.almacen.guardar("ventas", v | {"comision": 0.0})
            cuenta["renueva"] = False
            await self.almacen.guardar("cuentas", cuenta)
        return cuenta

    # ----- cierre -----
    async def anular(self, venta_id: str, vendedor: str | None = None, ahora: datetime | None = None) -> dict:
        """Sin pagar: se borra de la lista. Pagada y sin activar (solo Héctor): pasa a devolución."""
        async with self.candado:
            v = await self._venta(venta_id, vendedor)
            if v["estado"] == "por_pagar":
                v["estado"] = "anulada"
            elif v["estado"] == "pagada" and vendedor is None:
                v["estado"] = "devolucion"
                cuenta = await self.almacen.leer("cuentas", v["celular"])
                if cuenta and cuenta["venta"] == venta_id:
                    await self.almacen.guardar("cuentas", cuenta | {"codigo_huella": ""})
            else:
                raise VentaInvalida("Esa venta no se puede anular.")
            v["cerrada_en"] = (ahora or datetime.now(LIMA)).isoformat()
            await self.almacen.guardar("ventas", v)
            return v

    async def devuelta(self, venta_id: str, operacion: str) -> dict:
        """Héctor ya le mandó su dinero al cliente."""
        async with self.candado:
            v = await self._venta(venta_id)
            if v["estado"] != "devolucion":
                raise VentaInvalida("Esa venta no tiene una devolución pendiente.")
            if len(operacion.strip()) < 6:
                raise VentaInvalida("Escribe el número de operación de la devolución.")
            v |= {"estado": "devuelta", "devolucion_operacion": operacion.strip()}
            await self.almacen.guardar("ventas", v)
            return v

    # ----- comisiones -----
    async def comisiones(self, vendedor: str, ahora: datetime | None = None) -> dict:
        ahora = ahora or datetime.now(LIMA)
        suma = {"espera": 0.0, "ganada": 0.0, "pagada": 0.0}
        for v in await self.almacen.buscar("ventas", comision_de=vendedor):
            if (en := comision(v, ahora)):
                suma[en] = round(suma[en] + v["comision"], 2)
        return suma

    async def pagar_comision(self, vendedor: str, operacion: str, monto: float, ahora: datetime | None = None) -> dict:
        """Héctor ya le pagó al vendedor todo lo ganado hasta ahora. Paga el 15 y el 30 de cada mes."""
        ahora = ahora or datetime.now(LIMA)
        operacion = operacion.strip()
        if len(operacion) < 6:
            raise VentaInvalida("Escribe el número de operación del pago al vendedor.")
        async with self.candado:
            ganadas = [v for v in await self.almacen.buscar("ventas", comision_de=vendedor)
                       if comision(v, ahora) == "ganada"]
            debe = round(sum(v["comision"] for v in ganadas), 2)
            if not ganadas:
                raise VentaInvalida("A ese vendedor no le debes comisiones.")
            if abs(debe - monto) > 0.001:   # entró otra mientras miraba el panel
                raise VentaInvalida(f"Ahora le debes S/ {debe:.2f}. Actualiza el panel y revisa el pago.")
            for v in ganadas:
                await self.almacen.guardar("ventas", v | {"comision_pago": operacion})
        return {"pagado": debe}

    # ----- listas -----
    async def lista(self, vendedor: str | None = None) -> list[dict]:
        ahora = datetime.now(LIMA)
        ventas = await self.almacen.buscar("ventas", **({"vendedor": vendedor} if vendedor else {}))
        cuentas = {c["celular"]: c for c in await self.almacen.buscar("cuentas")}
        salida = []
        for v in sorted(ventas, key=lambda v: v["creada"], reverse=True):
            c = cuentas.get(v["celular"])
            actual = bool(c and c["venta"] == v["id"])
            f = {k: v[k] for k in ("id", "nombre", "celular", "plan", "monto", "estado", "creada", "pagada_en",
                                   "activada_en", "cerrada_en", "codigo_yape")}
            f |= {"asistida": v.get("asistida", 0), "devolver": por_devolver(v)}
            if v.get("comision_de") == (vendedor or v.get("comision_de")):
                f |= {"comision": v.get("comision", 0), "comision_estado": comision(v, ahora),
                      "comision_desde": v.get("comision_desde")}
            if v["estado"] == "activa" and actual:
                f |= {"garantia_hasta": c["garantia_hasta"], "renueva": c["renueva"],
                      "vence": (await self.planes.almacen.leer(c["usuario_id"])).vence}
            if vendedor is None:
                f |= {"vendedor": v["vendedor"], "operacion": v["operacion"], "actual": actual,
                      "comision_de": v.get("comision_de", "")}
            salida.append(f)
        return salida

    async def telefonos(self) -> dict[str, str]:
        """Celular → usuario de cada cliente, para saber de quién es una llamada desviada."""
        return {c["celular"]: c["usuario_id"] for c in await self.almacen.buscar("cuentas") if c["token_huella"]}

    async def nombre_de(self, usuario_id: str) -> str:
        """El primer nombre del cliente, para que la central diga de quién es asistente. "" si no se sabe."""
        try:
            for c in await self.almacen.buscar("cuentas", usuario_id=usuario_id):
                if v := await self.almacen.leer("ventas", c["venta"]):
                    return v["nombre"].split()[0]
        except httpx.HTTPError:
            pass   # sin base de datos la llamada se atiende igual, sin nombrar a nadie
        return ""


ventas = Ventas()
