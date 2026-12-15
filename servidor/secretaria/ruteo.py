"""Dónde se entrelazan Aduana y la Secretaria.

El portero de Aduana (0-6 s, sin IA) decide primero. Si el dueño del número
tiene Secretaria VIP, este módulo ajusta la decisión:

  portero dice      | cliente con Secretaria                 | resultado
  ------------------+----------------------------------------+------------------
  pasar (emergencia | —                                      | pasar (igual)
   o lista blanca)  |                                        |
  colgar (robot)    | —                                      | colgar: no gasta minutos
  ia/grabado (spam) | también tiene Aduana                   | troleo (igual)
                    | solo Secretaria                        | colgar
  ia (persona)      | le quedan minutos                      | secretaria
                    | sin minutos                            | buzon (grabado, sin IA)

Clientes sin ficha de Secretaria: la decisión del portero no cambia.
"""

from __future__ import annotations

from app.portero import Decision

from .minutos import Saldo
from .modelos import Ficha


def rutear(d: Decision, ficha: Ficha | None, saldo: Saldo | None) -> Decision:
    if ficha is None or not ficha.tiene("secretaria"):
        return d
    if d.accion in ("pasar", "colgar"):
        return d
    if d.spam:
        if ficha.tiene("aduana"):
            return d
        return Decision("colgar", f"{d.motivo}; cliente solo con Secretaria: no se trolea", spam=True)
    if saldo is not None and saldo.agotado:
        return Decision("buzon", "persona real pero se acabaron los minutos del plan: buzón grabado")
    return Decision("secretaria", "persona real: atiende la Secretaria VIP")


def para_dialplan(d: Decision, ficha: Ficha | None) -> str:
    """Lo que lee extensions.conf: 'secretaria/<cliente>' o 'buzon/<cliente>' o la palabra sola."""
    if d.accion in ("secretaria", "buzon") and ficha:
        return f"{d.accion}/{ficha.cliente_id}"
    return d.accion
