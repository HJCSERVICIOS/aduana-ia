"""Entrada a la app de Secretaria VIP: celular + código de 6 cifras por WhatsApp.

Plan de seguridad de la APK (Héctor 16-dic): la app no guarda la clave de nadie.
1. El cliente escribe su celular → le llega un código por WhatsApp (dura 5 min, 5 intentos).
2. Lo escribe en la app → recibe una «llave de sesión» de 30 días, atada a ese celular.
3. La app guarda la llave cifrada con el Keystore de Android; aquí solo guardamos su huella
   (sha256), así que ni robando la base se pueden usar las llaves.

No decimos si un número es cliente o no (siempre «si es cliente, le llegará el código»), para
que nadie pueda averiguar quién es cliente probando números.

Esqueleto: las sesiones viven en memoria (un reinicio obliga a volver a entrar). Al encender,
pasarlas a Supabase (tabla con RLS y sin políticas: solo el service role las lee).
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

    def _cupo(self, clave: str, tope: int, ahora: datetime) -> bool:
        recientes = [t for t in self._pedidos.get(clave, []) if ahora - t < VENTANA_CODIGOS]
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
        codigo = f"{secrets.randbelow(10**6):06d}"
        self._codigos[celular] = _Codigo(cliente_id, self._huella_codigo(celular, codigo),
                                         ahora + timedelta(minutes=MINUTOS_CODIGO))
        return codigo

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
