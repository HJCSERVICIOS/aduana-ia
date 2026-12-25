"""Comisiones de los vendedores (Héctor 15-dic, 8:24).

Cada vendedor (por ejemplo, un visitador médico) tiene un CÓDIGO propio. El doctor lo pone al
registrarse y queda en su ficha. Así sabemos a quién pagarle, sin papeles.

  - Bono: S/10 fijos por cada doctor que pasa a VIP después de su semana de prueba.
          Se gana con el PRIMER pago VIP del doctor. Se acumula una semana y se le paga.
  - Residual: 5 % de CADA pago del doctor SIN IGV (su mes y también sus recargas), mientras siga
          pagando. Cada residual se le paga 15 días después de ese pago (Héctor 15-dic 8:31).
  - La prueba gratis (15 min) la pagamos nosotros: no se le descuenta al vendedor.
  - El vendedor ve sus doctores, el plan y lo que ganó. NUNCA sus llamadas, recados ni agenda.

El doctor paga por YAPE a la cuenta de la empresa. Quien revisa el Yape confirma el pago con
POST /secretaria/pagos (con el número de operación, para no contarlo dos veces).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .modelos import PLANES, Ficha

LIMA = ZoneInfo("America/Lima")
IGV = 0.18
BONO_ALTA = 10.00
RESIDUAL = 0.05
RESIDUAL_MESES: int | None = None   # None = mientras el doctor pague (Héctor 8:31)
DIAS_BONO = 7        # el bono se acumula una semana y se paga
DIAS_RESIDUAL = 15   # cada residual se paga 15 días después del pago del doctor


@dataclass
class Vendedor:
    codigo: str          # "JUAN-PEREZ" o "VM0001": lo que el doctor escribe al registrarse
    nombre: str
    celular: str = ""
    activo: bool = True
    trato: str = ""      # "señorita", "señor"...: "Señorita María del Pilar, su doctor Juan Guevara ha cancelado..."
    clave_huella: str = ""   # para entrar a /vender (vendedor_app.py); la clave misma no se guarda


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
    pagar_desde: date | None = None
    pagada: bool = False
    id: str = ""

    def __post_init__(self):
        if self.pagar_desde is None:
            dias = DIAS_BONO if self.tipo == "bono" else DIAS_RESIDUAL
            self.pagar_desde = self.fecha.date() + timedelta(days=dias)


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
             ahora: datetime, recarga: bool = False) -> list[Movimiento]:
    """Las comisiones que genera UN pago confirmado del doctor (su plan o una recarga)."""
    if not ficha.vendedor or monto_con_igv <= 0 or (not recarga and not es_plan_vip(plan)):
        return []
    base = neto(monto_con_igv)
    movs = []
    if pagos_vip_previos == 0 and not recarga:   # primer pago VIP: el doctor se quedó después de la prueba
        movs.append(Movimiento(ficha.vendedor, ficha.cliente_id, "bono", BONO_ALTA, ahora, plan, base, ficha.negocio))
    if RESIDUAL_MESES is None or pagos_vip_previos < RESIDUAL_MESES:
        movs.append(Movimiento(ficha.vendedor, ficha.cliente_id, "residual", round(base * RESIDUAL, 2), ahora,
                               plan, base, ficha.negocio))
    return movs


def por_pagar(movs: list[Movimiento], hoy: date) -> list[Movimiento]:
    """Lo que ya toca pagarle (bonos de hace una semana, residuales de hace 15 días)."""
    return [m for m in movs if not m.pagada and m.pagar_desde <= hoy]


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
        "por_cobrar_ya": round(sum(m.monto for m in por_pagar(movs, date.today())), 2),
        "por_cobrar_despues": round(sum(m.monto for m in movs if not m.pagada and m.pagar_desde > date.today()), 2),
        "detalle": [{"doctor": m.negocio or m.cliente_id, "plan": m.plan, "tipo": m.tipo, "monto": m.monto,
                     "fecha": m.fecha.date().isoformat(), "se_paga": m.pagar_desde.isoformat(),
                     "pagada": m.pagada} for m in del_mes],
    }


def texto_cuenta(c: dict) -> str:
    """Para mandárselo al vendedor por WhatsApp."""
    s = lambda x: f"S/{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")  # noqa: E731
    return (f"💼 {c['vendedor']} ({c['codigo']}), tu cuenta de {c['mes']}:\n"
            f"• {c['doctores_nuevos']} doctor(es) nuevo(s) en VIP: {s(c['bonos'])} de bono\n"
            f"• {c['doctores_que_pagaron']} doctor(es) pagaron su mes: {s(c['residual'])} de residual\n"
            f"Total del mes: {s(c['total'])}\n"
            f"Listo para cobrar: {s(c['por_cobrar_ya'])} · Por liquidar más adelante: {s(c['por_cobrar_despues'])}")


async def estado_de_clientes(libreta, codigo: str, hoy: date) -> list[dict]:
    """Héctor 16-dic 04:36: el vendedor ve, por cada cliente suyo, si está al día, si debe su mes o si tiene
    algo adicional por cobrar (una recarga pedida y no pagada). Solo plan y pagos: nunca llamadas ni recados."""
    from . import activacion, cobro
    from .modelos import PLANES
    salida = []
    for f in await libreta.todas_las_fichas():
        if f.vendedor != codigo:
            continue
        nombre = cobro.trato_tarjeta(f)
        p = PLANES.get(f.plan, {})
        pendiente = await libreta.cobro_reciente(f.cliente_id)
        if p.get("por_pagar"):
            e = activacion.estado(f, datetime.now(LIMA))
            debe = pendiente.monto if pendiente and e["fase"] == "por_pagar" else 0.0
            salida.append({"cliente": nombre, "plan": pendiente.plan if debe else f.plan, "debe": round(debe, 2),
                           "estado": e["texto"].rstrip("."), "adicional": 0.0})
            continue
        if p.get("prueba"):
            fin = cobro.fin_prueba(f)
            estado = f"prueba gratis hasta el {fin:%d/%m}" if fin and hoy <= fin else "prueba vencida: aún no paga"
            debe = 0.0
        elif cobro.vencido(f, hoy):
            estado = f"⚠️ VENCIDO desde el {date.fromisoformat(f.pagado_hasta):%d/%m}"
            debe = p.get("precio", 0.0)
        else:
            hasta = f" hasta el {date.fromisoformat(f.pagado_hasta):%d/%m}" if f.pagado_hasta else ""
            estado = f"al día{hasta}"
            debe = 0.0
        adicional = 0.0
        if pendiente and pendiente.plan.startswith("recarga"):
            adicional = pendiente.monto
        elif pendiente and not debe:
            debe = pendiente.monto      # pidió su plan (QR enviado) y aún no paga
        salida.append({"cliente": nombre, "plan": f.plan, "estado": estado, "debe": round(debe, 2),
                       "adicional": round(adicional, 2)})
    return salida


def texto_estado_clientes(filas: list[dict]) -> str:
    if not filas:
        return "Aún no tiene clientes registrados."
    s = lambda x: f"S/{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")  # noqa: E731
    lineas = ["👥 Sus clientes:"]
    for x in filas:
        extra = (f" · por cobrar {s(x['debe'])}" if x["debe"] else "") + \
            (f" · adicional (recarga) {s(x['adicional'])}" if x["adicional"] else "")
        lineas.append(f"• {x['cliente']} — {x['plan'].replace('_', ' ').upper()} — {x['estado']}{extra}")
    total = sum(x["debe"] + x["adicional"] for x in filas)
    if total:
        lineas.append(f"Total por cobrar a sus clientes: {s(total)}")
    return "\n".join(lineas)
