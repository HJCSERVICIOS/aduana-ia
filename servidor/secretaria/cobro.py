"""Cobro mensual por Yape (Héctor 15-dic, 8:32).

Como en el negocio del pollo: cuando el mes del doctor está por vencer, le llega a SU celular por
WhatsApp la imagen del Yape de la empresa con el MONTO exacto que tiene que pagar. Sin códigos
(Héctor: la gente los olvida). El doctor manda la captura del Yapeo desde su mismo celular y el bot
cruza celular + nombre + monto con el aviso de Yape (yape.py). Su vendedor acumula el residual.

  - 3 días antes de vencer y el día que vence: recordatorio con la imagen del Yape.
  - Si vence y no paga, las llamadas van al buzón (no se pierde ninguna) hasta que pague.
"""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta

import uuid
from dataclasses import dataclass, field

from .modelos import PLANES, Ficha

YAPE_QR = os.getenv("SECRETARIA_YAPE_QR", "/srv/privado/yape-qr.png")   # imagen del QR (si no hay texto)
YAPE_QR_TEXTO = os.getenv("SECRETARIA_YAPE_QR_TEXTO", "")                 # contenido del QR: se dibuja nítido   # la imagen del Yape de la empresa
YAPE_NUMERO = os.getenv("SECRETARIA_YAPE_NUMERO", "")                   # el celular del Yape
YAPE_TITULAR = os.getenv("SECRETARIA_YAPE_TITULAR", "")                 # a nombre de quién sale
DIAS_PERIODO = 30
AVISAR_ANTES = (3, 0)   # días antes del vencimiento en que se manda el cobro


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


def tarjeta_png(ficha: Ficha) -> bytes:
    """La tarjeta de Yape de ESTE doctor: su nombre, el monto de su plan y el QR de la empresa."""
    from .tarjeta_yape import tarjeta
    p = PLANES[ficha.plan]
    vence = f" · vence el {date.fromisoformat(ficha.pagado_hasta).strftime('%d/%m')}" if ficha.pagado_hasta else ""
    nombre_plan = "Ilimitado" if ficha.plan == "ilimitado" else ficha.plan.replace("_", " ").upper()
    return tarjeta(trato_tarjeta(ficha), p["precio"], YAPE_NUMERO,
                   detalle=f"Plan {nombre_plan} · {p['minutos']} minutos{vence}",
                   texto_qr=YAPE_QR_TEXTO, ruta_imagen=YAPE_QR)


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
    nombre_plan = "Ilimitado" if ficha.plan == "ilimitado" else ficha.plan.replace("_", " ").upper()
    return tarjeta_confirmacion(nombre, monto, lineas=[
        "Tu Secretaria VIP está activa", f"30 días, hasta el {hasta}",
        f"Plan {nombre_plan} · {p['minutos']} minutos para tus llamadas"])


def nuevo_cobro(ficha: Ficha, ahora: datetime) -> Cobro:
    return Cobro(ficha.cliente_id, ficha.movil, PLANES[ficha.plan]["precio"], ficha.plan, ahora)


def mensaje(ficha: Ficha, vocativo: str, hoy: date) -> dict:
    """El WhatsApp del cobro: texto + imagen del Yape. n8n lo manda al celular del doctor."""
    p = PLANES[ficha.plan]
    monto = f"S/{p['precio']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    vence = date.fromisoformat(ficha.pagado_hasta)
    cuando = "hoy" if vence == hoy else f"el {vence.strftime('%d/%m')}"
    a_quien = f" a nombre de {YAPE_TITULAR}" if YAPE_TITULAR else ""
    numero = f" ({YAPE_NUMERO})" if YAPE_NUMERO else ""
    texto = (f"💜 {vocativo}, su secretaria personal vence {cuando}. Para que siga contestando sus llamadas, "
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
