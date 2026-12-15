"""Tope de minutos de IA por plan.

Idea tomada de las recepcionistas de EE. UU. (Upfirst no cobra el spam ni los
cuelgues cortos): aquí el portero de Aduana cuelga a los robots ANTES de que
la IA conteste, así que el spam nunca gasta minutos del cliente.
"""

from __future__ import annotations

from dataclasses import dataclass

from .modelos import AVISO_CONSUMO, Ficha

SEGUNDOS_GRATIS = 15        # una llamada que corta antes de esto no se cobra
MAX_SEGUNDOS_LLAMADA = 240  # ninguna llamada con la secretaria pasa de 4 minutos


@dataclass
class Saldo:
    usados_s: int
    plan_s: int

    @property
    def queda_s(self) -> int:
        return max(0, self.plan_s - self.usados_s)

    @property
    def agotado(self) -> bool:
        return self.queda_s <= 0

    @property
    def avisar(self) -> bool:
        return self.usados_s >= self.plan_s * AVISO_CONSUMO

    def segundos_para_llamada(self) -> int:
        """Lo que puede durar la próxima llamada sin pasarse del plan."""
        return min(MAX_SEGUNDOS_LLAMADA, self.queda_s)


async def saldo(libreta, ficha: Ficha) -> Saldo:
    return Saldo(await libreta.segundos_usados(ficha.cliente_id), ficha.minutos_plan * 60)


def a_cobrar(duracion_s: float) -> int:
    return 0 if duracion_s < SEGUNDOS_GRATIS else int(round(duracion_s))


async def registrar(libreta, ficha: Ficha, duracion_s: float) -> tuple[Saldo, bool]:
    """Suma la llamada. Devuelve el saldo nuevo y si recién cruzó el 80 % (para avisar una vez)."""
    antes = await saldo(libreta, ficha)
    await libreta.sumar_segundos(ficha.cliente_id, a_cobrar(duracion_s))
    despues = await saldo(libreta, ficha)
    return despues, (despues.avisar and not antes.avisar)


def decir_tiempo(segundos: int) -> str:
    """'2 min 05 s', '45 s', '0 s'."""
    m, s = divmod(max(0, int(segundos)), 60)
    return f"{m} min {s:02d} s" if m else f"{s} s"
