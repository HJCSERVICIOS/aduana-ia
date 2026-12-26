"""Comisiones de los vendedores (Héctor 25-dic; reemplaza el bono de S/10 y el 5 %).

Cada vendedor (por ejemplo, un visitador médico) tiene un CÓDIGO propio. El doctor lo pone al
registrarse y queda en su ficha. Así sabemos a quién pagarle, sin papeles.

  - Venta («bono»): S/40 fijos por cada cliente que paga su activación asistida de S/50 (S/42,37 sin IGV) junto con
          su primer mes. Se le paga desde el día 8, cuando el cliente ya no puede pedir devolución.
  - Renovación («residual»): S/5 fijos por cada mes que su cliente vuelve a pagar, mientras siga pagando.
          Se le paga 15 días después de ese pago. El primer mes y las recargas no generan renovación.
  - Se paga el 15 y el 30 de cada mes (en febrero, el último día), y solo por los clientes que ese día siguen
    suscritos (Héctor 25-dic, 21:14). La del que canceló queda retenida: si vuelve, se le paga.
  - Si se le devuelve el dinero al cliente, esa venta no paga comisión.
  - El vendedor ve sus doctores, el plan y lo que ganó. NUNCA sus llamadas, recados ni agenda.

El doctor paga por YAPE a la cuenta de la empresa. Quien revisa el Yape confirma el pago con
POST /secretaria/pagos (con el número de operación, para no contarlo dos veces).
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .modelos import PLANES, Ficha

LIMA = ZoneInfo("America/Lima")
IGV = 0.18
BONO_ALTA = 40.00
RESIDUAL = 5.00
DIAS_BONO = 8        # el día 8: ya pasaron los 7 días con devolución
DIAS_DE_PAGO = (15, 30)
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


def calcular(ficha: Ficha, plan: str, monto_con_igv: float, inscripcion: float,
             ahora: datetime, recarga: bool = False) -> list[Movimiento]:
    """La comisión que genera UN pago confirmado del cliente.

    inscripcion: qué parte de ese pago es su activación asistida. Con ella es una venta; sin ella, una renovación."""
    if not ficha.vendedor or monto_con_igv <= 0 or recarga or not es_plan_vip(plan):
        return []
    if inscripcion > 0:
        return [Movimiento(ficha.vendedor, ficha.cliente_id, "bono", BONO_ALTA, ahora, plan, neto(inscripcion),
                           ficha.negocio)]
    return [Movimiento(ficha.vendedor, ficha.cliente_id, "residual", RESIDUAL, ahora, plan, neto(monto_con_igv),
                       ficha.negocio)]


def dia_de_pago(desde: date) -> date:
    """El primer 15 o 30 a partir de ese día. Febrero no tiene 30: es su último día."""
    ultimo = calendar.monthrange(desde.year, desde.month)[1]
    for dia in DIAS_DE_PAGO:
        if desde.day <= min(dia, ultimo):
            return desde.replace(day=min(dia, ultimo))
    return dia_de_pago(desde.replace(day=1) + timedelta(days=ultimo))      # el 31 pasa al 15 del mes siguiente


def por_pagar(movs: list[Movimiento], hoy: date, cancelados: set[str] = frozenset()) -> list[Movimiento]:
    """Lo que ya toca pagarle (ventas con 8 días, renovaciones con 15), sin los clientes que cancelaron."""
    return [m for m in movs if not m.pagada and m.pagar_desde <= hoy and m.cliente_id not in cancelados]


async def cancelados(libreta, movs: list[Movimiento]) -> set[str]:
    """De esos clientes, los que cancelaron su suscripción (aunque aún atienda hasta fin de mes) o borraron su cuenta.
    Al que solo se le venció el mes no se le cuenta: no canceló."""
    salida = set()
    for cliente_id in {m.cliente_id for m in movs if not m.pagada}:
        f = await libreta.ficha(cliente_id)
        baja = (f.desafiliacion or {}) if f else {}
        if not f or baja.get("hasta") or (baja.get("fecha") and PLANES.get(f.plan, {}).get("por_pagar")):
            salida.add(cliente_id)
    return salida


def cuenta(movs: list[Movimiento], vendedor: Vendedor, mes: str, cancelados: set[str] = frozenset()) -> dict:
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
        "por_cobrar_ya": round(sum(m.monto for m in por_pagar(movs, date.today(), cancelados)), 2),
        "por_cobrar_despues": round(sum(m.monto for m in movs if not m.pagada and m.pagar_desde > date.today()
                                        and m.cliente_id not in cancelados), 2),
        "retenido": round(sum(m.monto for m in movs if not m.pagada and m.cliente_id in cancelados), 2),
        "detalle": [{"doctor": m.negocio or m.cliente_id, "plan": m.plan, "tipo": m.tipo, "monto": m.monto,
                     "fecha": m.fecha.date().isoformat(), "se_paga": dia_de_pago(m.pagar_desde).isoformat(),
                     "pagada": m.pagada} for m in del_mes],
    }


def texto_cuenta(c: dict) -> str:
    """Para mandárselo al vendedor por WhatsApp."""
    s = lambda x: f"S/{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")  # noqa: E731
    return (f"💼 {c['vendedor']} ({c['codigo']}), tu cuenta de {c['mes']}:\n"
            f"• {c['doctores_nuevos']} venta(s): {s(c['bonos'])}\n"
            f"• {c['doctores_que_pagaron']} cliente(s) renovaron: {s(c['residual'])}\n"
            f"Total del mes: {s(c['total'])}\n"
            f"Listo para cobrar: {s(c['por_cobrar_ya'])} · Por liquidar más adelante: {s(c['por_cobrar_despues'])}"
            + (f"\nRetenido porque el cliente canceló: {s(c['retenido'])}" if c["retenido"] else "")
            + "\nLos pagos son el 15 y el 30 de cada mes.")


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
