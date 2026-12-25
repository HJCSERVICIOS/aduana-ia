"""Entrada a la app de Secretaria VIP: celular + código de 6 cifras por WhatsApp.

Plan de seguridad de la APK (Héctor 16-dic): la app no guarda la clave de nadie.
1. El cliente escribe su celular → le llega un código por WhatsApp (dura 5 min, 5 intentos).
2. Lo escribe en la app → recibe una «llave de sesión» de 30 días, atada a ese celular.
3. La app guarda la llave cifrada con el Keystore de Android; aquí solo guardamos su huella
   (sha256), así que ni robando la base se pueden usar las llaves.

No decimos si un número es cliente o no (siempre «si es cliente, le llegará el código»), para
que nadie pueda averiguar quién es cliente probando números.

Las sesiones viven aquí en memoria y, con Supabase conectado, también en la tabla secretaria_sesiones
(solo su huella; ver BuscadorDeSesiones), así un reinicio no saca a nadie. Los códigos solo viven en memoria:
duran 5 minutos.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

MINUTOS_CODIGO = 5
INTENTOS_CODIGO = 5
CODIGOS_POR_VENTANA = 3          # por celular...
VENTANA_CODIGOS = timedelta(minutes=15)
PEDIDOS_POR_IP = 10              # ...y por IP, en la misma ventana
ENTRADAS_POR_IP = 30             # códigos probados desde una IP, en la misma ventana
CODIGOS_POR_DIA = 10             # por celular: sin esto, probando día y noche se acierta tarde o temprano
MAX_CLAVES = 5000                # contadores en memoria: pasado esto se botan los que ya vencieron
DIAS_SESION = 30


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


def _huella(texto: str) -> str:
    return hashlib.sha256(texto.encode()).hexdigest()


@dataclass
class _Codigo:
    cliente_id: str
    huella: str
    vence: datetime
    intentos: int = 0


@dataclass
class Sesion:
    cliente_id: str
    celular: str
    equipo: str
    vence: datetime


@dataclass
class Accesos:
    """Códigos y sesiones de la app. `pimienta` es un secreto del servidor (sale del .env)."""
    pimienta: str = field(default_factory=lambda: secrets.token_hex(32))
    _codigos: dict[str, _Codigo] = field(default_factory=dict)
    _pedidos: dict[str, list[datetime]] = field(default_factory=dict)
    _sesiones: dict[str, Sesion] = field(default_factory=dict)

    def _huella_codigo(self, celular: str, codigo: str) -> str:
        return hmac.new(self.pimienta.encode(), f"{celular}:{codigo}".encode(), hashlib.sha256).hexdigest()

    def _cupo(self, clave: str, tope: int, ahora: datetime, ventana: timedelta = VENTANA_CODIGOS) -> bool:
        if len(self._pedidos) > MAX_CLAVES:   # que nadie llene la memoria pidiendo con miles de números
            self._pedidos = {k: v for k, v in self._pedidos.items() if v and ahora - v[-1] < timedelta(days=1)}
        recientes = [t for t in self._pedidos.get(clave, []) if ahora - t < ventana]
        if len(recientes) >= tope:
            self._pedidos[clave] = recientes
            return False
        self._pedidos[clave] = recientes + [ahora]
        return True

    def pedir_codigo(self, celular: str, cliente_id: str | None, ip: str = "",
                     ahora: datetime | None = None) -> str | None:
        """Devuelve el código a mandar por WhatsApp, o None (no es cliente o pidió demasiados).
        Quien llama a la API recibe la misma respuesta en ambos casos."""
        ahora = ahora or _ahora()
        if ip and not self._cupo(f"ip:{ip}", PEDIDOS_POR_IP, ahora):
            return None
        if not cliente_id or not self._cupo(f"cel:{celular}", CODIGOS_POR_VENTANA, ahora):
            return None
        if not self._cupo(f"dia:{celular}", CODIGOS_POR_DIA, ahora, timedelta(days=1)):
            return None
        codigo = f"{secrets.randbelow(10**6):06d}"
        self._codigos[celular] = _Codigo(cliente_id, self._huella_codigo(celular, codigo),
                                         ahora + timedelta(minutes=MINUTOS_CODIGO))
        return codigo

    def puede_probar(self, ip: str, ahora: datetime | None = None) -> bool:
        return not ip or self._cupo(f"entrar:{ip}", ENTRADAS_POR_IP, ahora or _ahora())

    def entrar(self, celular: str, codigo: str, equipo: str = "",
               ahora: datetime | None = None) -> tuple[str, Sesion] | None:
        """Código correcto → (llave, sesión). La llave se entrega UNA vez y aquí no se guarda."""
        ahora = ahora or _ahora()
        c = self._codigos.get(celular)
        if not c or ahora > c.vence or c.intentos >= INTENTOS_CODIGO:
            self._codigos.pop(celular, None)
            return None
        c.intentos += 1
        if not hmac.compare_digest(c.huella, self._huella_codigo(celular, codigo.strip())):
            return None
        del self._codigos[celular]                       # un código sirve una sola vez
        return self.abrir(c.cliente_id, celular, equipo, ahora=ahora)

    def abrir(self, cliente_id: str, celular: str, equipo: str = "", dura: timedelta = timedelta(days=DIAS_SESION),
              ahora: datetime | None = None) -> tuple[str, Sesion]:
        """Ya demostró quién es (código de WhatsApp, código de activación o clave de vendedor)."""
        llave = secrets.token_urlsafe(32)
        s = Sesion(cliente_id, celular, equipo[:80], (ahora or _ahora()) + dura)
        self._sesiones[_huella(llave)] = s
        return llave, s

    def puede_intentar(self, quien: str, ip: str = "", ahora: datetime | None = None) -> bool:
        """Freno a quien prueba códigos o claves: 5 intentos por persona y 30 por IP cada 15 minutos."""
        ahora = ahora or _ahora()
        return (not ip or self._cupo(f"prueba-ip:{ip}", 30, ahora)) and self._cupo(f"prueba:{quien}", 5, ahora)

    def sesion(self, llave: str | None, ahora: datetime | None = None) -> Sesion | None:
        if not llave:
            return None
        s = self._sesiones.get(_huella(llave))
        if s and (ahora or _ahora()) > s.vence:
            del self._sesiones[_huella(llave)]
            return None
        return s

    def salir(self, llave: str) -> bool:
        return self._sesiones.pop(_huella(llave), None) is not None

    def cerrar_todas(self, cliente_id: str) -> int:
        """Celular perdido o robado: el cliente (o nosotros) cierra todas sus sesiones."""
        fuera = [h for h, s in self._sesiones.items() if s.cliente_id == cliente_id]
        for h in fuera:
            del self._sesiones[h]
        return len(fuera)

    def de_cliente(self, cliente_id: str) -> list[tuple[str, Sesion]]:
        ahora = _ahora()
        return [(h, s) for h, s in self._sesiones.items() if s.cliente_id == cliente_id and ahora <= s.vence]

    def cerrar_huella(self, cliente_id: str, huella: str) -> bool:
        """Cierra UNA sesión, solo si es de ese cliente."""
        s = self._sesiones.get(huella)
        if not s or s.cliente_id != cliente_id:
            return False
        del self._sesiones[huella]
        return True


class BuscadorDeSesiones:
    """Une las sesiones en memoria con las guardadas en la base (Supabase). La memoria va primero."""

    def __init__(self, accesos: Accesos, libreta):
        self.accesos, self.lib = accesos, libreta

    async def guardar(self, llave: str, s: Sesion) -> None:
        """Llamar justo después de crear una sesión: si no, un reinicio la olvida."""
        await self.lib.guardar_sesion_app(_huella(llave), s)

    async def buscar(self, llave: str | None) -> Sesion | None:
        if not llave:
            return None
        return self.accesos.sesion(llave) or await self.lib.sesion_app(_huella(llave))

    async def salir(self, llave: str) -> None:
        await self.lib.borrar_sesion_app(_huella(llave))   # primero la base: si falla, se avisa y no queda a medias
        self.accesos.salir(llave)

    async def cerrar_todas(self, cliente_id: str) -> int:
        en_base = await self.lib.borrar_sesiones_app(cliente_id)
        return max(en_base, self.accesos.cerrar_todas(cliente_id))

    async def listar(self, cliente_id: str) -> dict[str, Sesion]:
        return {**dict(await self.lib.sesiones_app(cliente_id)), **dict(self.accesos.de_cliente(cliente_id))}

    async def cerrar_una(self, cliente_id: str, id_corto: str) -> bool:
        """id_corto = los primeros 16 de la huella (lo que ve la app). Solo entre las SUYAS."""
        for h in await self.listar(cliente_id):
            if h[:16] == id_corto:
                await self.lib.borrar_sesion_app(h)
                self.accesos.cerrar_huella(cliente_id, h)
                return True
        return False
