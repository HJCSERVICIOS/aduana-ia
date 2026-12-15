"""Comisiones de los vendedores (Héctor 15-dic, 8:24).

Cada vendedor (por ejemplo, un visitador médico) tiene un CÓDIGO propio. El doctor lo pone al
registrarse y queda en su ficha. Así sabemos a quién pagarle, sin papeles.

  - Bono: S/10 fijos por cada doctor que pasa a VIP después de su semana de prueba.
          Se gana con el PRIMER pago VIP del doctor (si no paga, no hay bono).
  - Residual: 5 % de lo que paga el doctor SIN IGV, cada mes que paga (también el primero).
  - La prueba gratis (15 min) la pagamos nosotros: no se le descuenta al vendedor.
  - El vendedor ve sus doctores, el plan y lo que ganó. NUNCA sus llamadas, recados ni agenda.

Los pagos los confirma la pasarela (vía n8n) con POST /secretaria/pagos. PROVISIONAL: falta definir
si el residual es de por vida o con tope de meses (RESIDUAL_MESES = None = de por vida).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from .modelos import PLANES, Ficha

IGV = 0.18
BONO_ALTA = 10.00
RESIDUAL = 0.05
RESIDUAL_MESES: int | None = None   # None = mientras el doctor pague


@dataclass
class Vendedor:
    codigo: str          # "JUAN-PEREZ" o "VM0001": lo que el doctor escribe al registrarse
    nombre: str
    celular: str = ""
    activo: bool = True


@dataclass
class Movimiento:
    """Una línea de la cuenta del vendedor."""
    codigo: str
    cliente_id: str
    tipo: str            # bono | residual
    monto: float         # soles
    fecha: datetime
    plan: str = ""
    pago_neto: float = 0.0
    negocio: str = ""    # para que el vendedor sepa de qué doctor es (no ve nada más)


def codigo_valido(codigo: str) -> str:
    """'vm 0001' → 'VM0001'. Solo letras, números y guion."""
    c = re.sub(r"[^A-Za-z0-9-]", "", (codigo or "").upper())
    if not 3 <= len(c) <= 20:
        raise ValueError("El código del vendedor debe tener de 3 a 20 letras o números")
    return c


def neto(monto_con_igv: float) -> float:
    return round(monto_con_igv / (1 + IGV), 2)


def es_plan_vip(plan: str) -> bool:
    p = PLANES.get(plan, {})
    return bool(p) and not p.get("prueba")


def calcular(ficha: Ficha, plan: str, monto_con_igv: float, pagos_vip_previos: int,
             ahora: datetime) -> list[Movimiento]:
    """Las comisiones que genera UN pago confirmado del doctor."""
    if not ficha.vendedor or not es_plan_vip(plan) or monto_con_igv <= 0:
        return []
    base = neto(monto_con_igv)
    movs = []
    if pagos_vip_previos == 0:   # primer pago VIP: el doctor se quedó después de la prueba
        movs.append(Movimiento(ficha.vendedor, ficha.cliente_id, "bono", BONO_ALTA, ahora, plan, base, ficha.negocio))
    if RESIDUAL_MESES is None or pagos_vip_previos < RESIDUAL_MESES:
        movs.append(Movimiento(ficha.vendedor, ficha.cliente_id, "residual", round(base * RESIDUAL, 2), ahora,
                               plan, base, ficha.negocio))
    return movs


def cuenta(movs: list[Movimiento], vendedor: Vendedor, mes: str) -> dict:
    """Lo que ve el vendedor de su mes: doctores, planes y montos. Sin llamadas ni recados."""
    del_mes = [m for m in movs if m.fecha.strftime("%Y-%m") == mes]
    bonos = [m for m in del_mes if m.tipo == "bono"]
    residual = [m for m in del_mes if m.tipo == "residual"]
    return {
        "vendedor": vendedor.nombre, "codigo": vendedor.codigo, "mes": mes,
        "doctores_nuevos": len(bonos),
        "doctores_que_pagaron": len({m.cliente_id for m in residual}),
        "bonos": round(sum(m.monto for m in bonos), 2),
        "residual": round(sum(m.monto for m in residual), 2),
        "total": round(sum(m.monto for m in del_mes), 2),
        "detalle": [{"doctor": m.negocio or m.cliente_id, "plan": m.plan, "tipo": m.tipo, "monto": m.monto,
                     "fecha": m.fecha.date().isoformat()} for m in del_mes],
    }


def texto_cuenta(c: dict) -> str:
    """Para mandárselo al vendedor por WhatsApp."""
    s = lambda x: f"S/{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")  # noqa: E731
    return (f"💼 {c['vendedor']} ({c['codigo']}), tu cuenta de {c['mes']}:\n"
            f"• {c['doctores_nuevos']} doctor(es) nuevo(s) en VIP: {s(c['bonos'])} de bono\n"
            f"• {c['doctores_que_pagaron']} doctor(es) pagaron su mes: {s(c['residual'])} de residual\n"
            f"Total: {s(c['total'])}")
