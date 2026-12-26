"""Cobro mensual por Yape (Héctor 15-dic, 8:32).

Como en el negocio del pollo: cuando el mes del doctor está por vencer, le llega a SU celular por
WhatsApp la imagen del Yape de la empresa con el MONTO exacto que tiene que pagar. Sin códigos
(Héctor: la gente los olvida). El doctor manda la captura del Yapeo desde su mismo celular y el bot
cruza celular + nombre + monto con el aviso de Yape (yape.py). Su vendedor acumula su comisión.

  - 3 días antes de vencer y el día que vence: recordatorio con la imagen del Yape.
  - Si vence y no paga, las llamadas van al buzón (no se pierde ninguna) hasta que pague.
"""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta

import uuid
from dataclasses import dataclass, field

from .asistente import su_secretaria
from .modelos import INSCRIPCION, PLANES, RECARGAS, Ficha

YAPE_QR = os.getenv("SECRETARIA_YAPE_QR", "/srv/privado/yape-qr.png")   # imagen del QR (si no hay texto)
YAPE_QR_TEXTO = os.getenv("SECRETARIA_YAPE_QR_TEXTO", "")                 # contenido del QR: se dibuja nítido   # la imagen del Yape de la empresa
YAPE_NUMERO = os.getenv("SECRETARIA_YAPE_NUMERO", "")                   # el celular del Yape
YAPE_TITULAR = os.getenv("SECRETARIA_YAPE_TITULAR", "")                 # a nombre de quién sale
DIAS_PERIODO = 30
# Se dice ANTES de que pague y cada vez que se habla de la devolución (Héctor 25-dic).
AVISO_DEVOLUCION = f" de su mes (la activación asistida de S/{INSCRIPCION:.0f} no se devuelve)"
AVISAR_ANTES = (3, 0, -1)   # días antes del vencimiento (−1 = el día después: ya está en buzón)


@dataclass
class Cobro:
    """Lo que se le pidió a un doctor: su código interno (él nunca lo ve), su celular y el monto exacto.

    Héctor 8:38: al mandarle el QR se genera por detrás un código único con el monto; luego, cuando de
    ESE celular llega la captura del Yape por ese monto, se sabe que es este cobro.
    """
    cliente_id: str
    celular: str
    monto: float
    plan: str
    creado: datetime
    pagado: bool = False
    id: str = field(default_factory=lambda: "C" + uuid.uuid4().hex[:8].upper())


def siguiente_vencimiento(ficha: Ficha, ahora: datetime) -> str:
    """Si paga antes de vencer, se suma al período que ya tenía; si no, cuenta desde hoy."""
    base = ahora.date()
    if ficha.pagado_hasta:
        actual = date.fromisoformat(ficha.pagado_hasta)
        if actual > base:
            base = actual
    return (base + timedelta(days=DIAS_PERIODO)).isoformat()


def vencido(ficha: Ficha, hoy: date) -> bool:
    return bool(ficha.pagado_hasta) and not PLANES.get(ficha.plan, {}).get("prueba") \
        and hoy > date.fromisoformat(ficha.pagado_hasta)


def toca_cobrar(ficha: Ficha, hoy: date) -> bool:
    if (ficha.desafiliacion or {}).get("hasta"):     # se desafilió: no se le cobra más
        return False
    if not ficha.pagado_hasta or PLANES.get(ficha.plan, {}).get("prueba") or ficha.ultimo_cobro == hoy.isoformat():
        return False
    faltan = (date.fromisoformat(ficha.pagado_hasta) - hoy).days
    return faltan in AVISAR_ANTES


def trato_tarjeta(ficha: Ficha) -> str:
    """Cómo se le saluda en las tarjetas: el trato y el nombre que ÉL eligió al registrarse.

    'el ingeniero Juan Guevara' → 'ingeniero Juan Guevara'; 'la arquitecta Ana Ríos' → 'arquitecta Ana Ríos';
    si eligió 'solo mi nombre' → 'Juan Guevara'. Nunca se pone 'doctor' a quien no lo es."""
    p = (ficha.profesional or "").strip()
    for art in ("el ", "la "):
        p = p.removeprefix(art)
    return p or ficha.nombre or ficha.negocio


def nombre_plan(plan: str) -> str:
    return "Ilimitado" if plan == "ilimitado" else plan.replace("_", " ").upper()


def concepto(c: "Cobro") -> tuple[str, str]:
    """('plan', 'vip_75') o ('recarga', '30'), según lo que se le pidió en el cobro."""
    if c.plan.startswith("recarga_"):
        return "recarga", c.plan.removeprefix("recarga_")
    return "plan", c.plan


def debe_inscripcion(ficha: Ficha) -> bool:
    """Nunca la pagó y todavía no es cliente: va sumada a su primer mes."""
    return not ficha.inscripcion and bool(PLANES.get(ficha.plan, {}).get("prueba"))   # incluye «por_pagar»


def precio(ficha: Ficha, plan: str = "", recarga: str = "") -> float:
    """Lo que ESTE cliente tiene que yapear: su recarga, su mes, o su primer mes con la activación asistida."""
    if recarga:
        return RECARGAS[recarga]["precio"]
    return round(PLANES[plan]["precio"] + (INSCRIPCION if debe_inscripcion(ficha) else 0), 2)


def inscripcion_en(ficha: Ficha, plan: str, monto: float) -> float:
    """Qué parte de un pago de ese plan es la activación asistida (0 si no la debe o el monto no la cubre)."""
    return INSCRIPCION if debe_inscripcion(ficha) and monto + 0.005 >= precio(ficha, plan) else 0.0


def desglose(ficha: Ficha, plan: str) -> str:
    """'S/79,90 de su primer mes + S/50,00 de activación asistida, un pago único', o '' si no la debe."""
    if not debe_inscripcion(ficha):
        return ""
    return f"{_soles(PLANES[plan]['precio'])} de su primer mes + {_soles(INSCRIPCION)} de activación asistida, un pago único"


def detalle(c: "Cobro", ficha: Ficha) -> str:
    tipo, cual = concepto(c)
    if tipo == "recarga":
        return f"Recarga · {RECARGAS[cual]['minutos']} minutos más"
    vence = f" · vence el {date.fromisoformat(ficha.pagado_hasta).strftime('%d/%m')}" \
        if ficha.pagado_hasta and cual == ficha.plan else ""
    linea = f"Plan {nombre_plan(cual)} · {PLANES[cual]['minutos']} minutos{vence}"
    if inscripcion_en(ficha, cual, c.monto):
        linea += f"\nPrimer mes {_soles(PLANES[cual]['precio'])} + activación asistida {_soles(INSCRIPCION)} (pago único)"
    return linea


def tarjeta_png(ficha: Ficha, c: "Cobro | None" = None) -> bytes:
    """La tarjeta de Yape de ESTE cliente: su trato y nombre, el monto de lo que se le pidió y el QR de la empresa."""
    from .tarjeta_yape import tarjeta
    c = c or Cobro(ficha.cliente_id, ficha.movil, precio(ficha, ficha.plan), ficha.plan, datetime.now())
    motivo = ("Tu recarga de minutos", "para tu Secretaria VIP") if concepto(c)[0] == "recarga" else \
        ("Tu Secretaria VIP requiere", "el pago de su sueldo")
    return tarjeta(trato_tarjeta(ficha), c.monto, YAPE_NUMERO, detalle=detalle(c, ficha),
                   texto_qr=YAPE_QR_TEXTO, ruta_imagen=YAPE_QR, motivo=motivo)


def confirmacion_png(ficha: Ficha, monto: float, recarga_min: int = 0, quedan_s: int = 0) -> bytes:
    """La tarjeta de 'pago confirmado' de ESTE doctor: hasta cuándo y con cuántos minutos."""
    from .minutos import decir_tiempo
    from .tarjeta_yape import tarjeta_confirmacion
    nombre = trato_tarjeta(ficha)
    if recarga_min:
        return tarjeta_confirmacion(nombre, monto, titulo="¡Recarga confirmada!",
                                    lineas=[f"+{recarga_min} minutos para tu Secretaria VIP",
                                            f"Ahora tienes {decir_tiempo(quedan_s)} este mes"])
    p = PLANES[ficha.plan]
    hasta = date.fromisoformat(ficha.pagado_hasta).strftime("%d/%m/%Y") if ficha.pagado_hasta else ""
    return tarjeta_confirmacion(nombre, monto, lineas=[
        "Tu Secretaria VIP está activa",
        f"30 días o hasta agotar los {p['minutos']} minutos",
        f"para tus llamadas · Plan {nombre_plan(ficha.plan)}",
        f"Tiempo de vigencia: 30 días, hasta el {hasta}"])


def nuevo_cobro(ficha: Ficha, ahora: datetime, que: str = "") -> Cobro:
    """que = plan ('vip_75') o recarga ('recarga_30'); vacío = renovar su plan actual."""
    que = que or ficha.plan
    monto = precio(ficha, recarga=que.removeprefix("recarga_")) if que.startswith("recarga_") else precio(ficha, que)
    return Cobro(ficha.cliente_id, ficha.movil, monto, que, ahora)


def _soles(x: float) -> str:
    return f"S/{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _como_pagar() -> str:
    a_quien = f" a nombre de {YAPE_TITULAR}" if YAPE_TITULAR else ""
    numero = f" ({YAPE_NUMERO})" if YAPE_NUMERO else ""
    return f"al Yape de la imagen{numero}{a_quien} y mándeme aquí la captura del Yapeo"


def mensaje_pedido(ficha: Ficha, c: Cobro, vocativo: str) -> dict:
    """WhatsApp cuando el cliente pide un plan, una recarga o subir de plan: texto + tarjeta con SU monto."""
    tipo, cual = concepto(c)
    if tipo == "recarga":
        que = f"su recarga de {RECARGAS[cual]['minutos']} minutos"
        despues = "Apenas la vea, se los sumo a los minutos que le quedan."
    else:
        que = f"su plan {nombre_plan(cual)} ({PLANES[cual]['minutos']} minutos al mes)"
        despues = f"Apenas la vea, le activo {su_secretaria(ficha)} personal por 30 días."
        if PLANES.get(ficha.plan, {}).get("por_pagar"):
            despues = "Apenas se confirme, le mando aquí su código de activación."
            if not ficha.activada:      # los 7 días con devolución son una sola vez
                despues += (f" Tiene 7 días de prueba: si no le gusta, le devolvemos {_soles(PLANES[cual]['precio'])}"
                            f"{AVISO_DEVOLUCION}.")
    partes = desglose(ficha, cual) if tipo == "plan" and inscripcion_en(ficha, cual, c.monto) else ""
    texto = (f"💜 {vocativo}, para {que} yapee {_soles(c.monto)} {f'({partes}) ' if partes else ''}{_como_pagar()}. "
             f"{despues}")
    return {"cliente_id": ficha.cliente_id, "celular": ficha.movil, "texto": texto,
            "imagen": f"/secretaria/cobro/{ficha.cliente_id}/tarjeta.png", "monto": c.monto, "cobro": c.id}


AVISAR_FIN_PRUEBA = (2, 0)   # días antes de que termine la prueba gratis


def fin_prueba(ficha: Ficha) -> date | None:
    p = PLANES.get(ficha.plan, {})
    if not p.get("prueba") or not ficha.prueba_desde:
        return None
    return (datetime.fromisoformat(ficha.prueba_desde) + timedelta(days=p["dias"])).date()


def toca_avisar_prueba(ficha: Ficha, hoy: date) -> bool:
    fin = fin_prueba(ficha)
    return bool(fin) and ficha.ultimo_cobro != hoy.isoformat() and (fin - hoy).days in AVISAR_FIN_PRUEBA


def mensaje_fin_prueba(ficha: Ficha, vocativo: str, hoy: date) -> dict:
    """Se le ofrece elegir plan; al responder «plan 59/75/99» o «ilimitado» le llega su tarjeta de Yape."""
    fin = fin_prueba(ficha)
    cuando = "hoy" if fin == hoy else f"el {fin.strftime('%d/%m')}"
    opciones = "\n".join(f"• «plan {k.removeprefix('vip_')}»: {PLANES[k]['minutos']} minutos al mes por "
                         f"{_soles(PLANES[k]['precio'])}" if k != "ilimitado" else
                         f"• «ilimitado»: {_soles(PLANES[k]['precio'])} al mes"
                         for k, p in PLANES.items() if not p.get("prueba"))
    texto = (f"💜 {vocativo}, su prueba gratis de la secretaria personal termina {cuando}. Para que siga "
             f"contestando sus llamadas, elija su plan respondiendo aquí:\n{opciones}\n"
             + (f"La primera vez se suma {_soles(INSCRIPCION)} de activación asistida, un pago único.\n"
                if debe_inscripcion(ficha) else "")
             + "Le mando la imagen del Yape con el monto exacto.")
    return {"cliente_id": ficha.cliente_id, "celular": ficha.movil, "texto": texto}


def mensaje(ficha: Ficha, vocativo: str, hoy: date) -> dict:
    """El WhatsApp del cobro: texto + imagen del Yape. n8n lo manda al celular del doctor."""
    p = PLANES[ficha.plan]
    monto = f"S/{p['precio']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    vence = date.fromisoformat(ficha.pagado_hasta)
    cuando = "hoy" if vence == hoy else f"el {vence.strftime('%d/%m')}"
    if vence < hoy:
        texto = (f"⏸️ {vocativo}, {su_secretaria(ficha)} personal venció el {vence.strftime('%d/%m')} y sus llamadas están "
                 f"yendo al buzón (no pierde ningún mensaje). Para reactivarla, yapee {_soles(p['precio'])} "
                 f"{_como_pagar()}. Apenas la vea, le activo 30 días desde hoy.")
        return {"cliente_id": ficha.cliente_id, "celular": ficha.movil, "texto": texto,
                "imagen": f"/secretaria/cobro/{ficha.cliente_id}/tarjeta.png", "monto": p["precio"],
                "vence": ficha.pagado_hasta}
    a_quien = f" a nombre de {YAPE_TITULAR}" if YAPE_TITULAR else ""
    numero = f" ({YAPE_NUMERO})" if YAPE_NUMERO else ""
    texto = (f"💜 {vocativo}, {su_secretaria(ficha)} personal vence {cuando}. Para que siga contestando sus llamadas, "
             f"yapee {monto} al Yape de la imagen{numero}{a_quien} y mándeme aquí la captura del Yapeo. "
             f"Apenas la vea, le activo su mes. ¡Gracias!")
    return {"cliente_id": ficha.cliente_id, "celular": ficha.movil, "texto": texto,
            "imagen": f"/secretaria/cobro/{ficha.cliente_id}/tarjeta.png",   # n8n la baja con su token
            "monto": p["precio"], "vence": ficha.pagado_hasta}


def identificar(fichas: list[Ficha], *, celular: str = "", nombre: str = "") -> list[Ficha]:
    """¿Qué doctor pagó? Por el celular desde el que manda la captura (o con que yapeó) y su nombre y apellido.

    Devuelve los que calzan: uno = listo; varios = que una persona elija; ninguno = revisar a mano.
    """
    from .libreta import mismo_nombre_completo
    digitos = "".join(ch for ch in celular if ch.isdigit())[-9:]
    if len(digitos) >= 3:   # Yape a veces muestra solo los últimos dígitos
        hallados = [f for f in fichas if (f.movil or "").endswith(digitos)]
        if len(hallados) > 1 and nombre:
            hallados = [f for f in hallados if mismo_nombre_completo(f.nombre, nombre)] or hallados
        if hallados:
            return hallados
    if nombre:
        return [f for f in fichas if f.nombre and mismo_nombre_completo(f.nombre, nombre)]
    return []
