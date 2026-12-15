"""Cobro mensual por Yape (Héctor 15-dic, 8:32).

Como en el negocio del pollo: cuando el mes del doctor está por vencer, le llega a SU celular por
WhatsApp la imagen del Yape de la empresa con el MONTO exacto que tiene que pagar y un CÓDIGO DE
PAGO propio de ese doctor ("SEC-4F2A"), que pone en el mensaje del Yape. Como cada cobro es
individual, al ver el Yape se sabe qué doctor pagó, y su vendedor acumula el residual.

  - 3 días antes de vencer y el día que vence: recordatorio con la imagen del Yape.
  - Quien revisa el Yape confirma con POST /secretaria/pagos (con el número de operación).
  - Si vence y no paga, las llamadas van al buzón (no se pierde ninguna) hasta que pague.
"""

from __future__ import annotations

import hashlib
import os
from datetime import date, datetime, timedelta

from .modelos import PLANES, Ficha

YAPE_QR = os.getenv("SECRETARIA_YAPE_QR", "/srv/yape/qr-empresa.png")   # la imagen del Yape de la empresa
YAPE_NUMERO = os.getenv("SECRETARIA_YAPE_NUMERO", "")                   # el celular del Yape
YAPE_TITULAR = os.getenv("SECRETARIA_YAPE_TITULAR", "")                 # a nombre de quién sale
DIAS_PERIODO = 30
AVISAR_ANTES = (3, 0)   # días antes del vencimiento en que se manda el cobro


def codigo_pago(ficha: Ficha) -> str:
    """Código corto y fijo por doctor para el mensaje del Yape: 'SEC-4F2A'."""
    return "SEC-" + hashlib.sha1(ficha.cliente_id.encode()).hexdigest()[:4].upper()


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


def mensaje(ficha: Ficha, vocativo: str, hoy: date) -> dict:
    """El WhatsApp del cobro: texto + imagen del Yape. n8n lo manda al celular del doctor."""
    p = PLANES[ficha.plan]
    monto = f"S/{p['precio']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    vence = date.fromisoformat(ficha.pagado_hasta)
    cuando = "hoy" if vence == hoy else f"el {vence.strftime('%d/%m')}"
    a_quien = f" a nombre de {YAPE_TITULAR}" if YAPE_TITULAR else ""
    numero = f" ({YAPE_NUMERO})" if YAPE_NUMERO else ""
    texto = (f"💜 {vocativo}, su asistente virtual vence {cuando}. Para que siga contestando sus llamadas, "
             f"yapee {monto} al Yape de la imagen{numero}{a_quien}.\n"
             f"En el mensaje del Yape escriba su código: *{codigo_pago(ficha)}*\n"
             f"Apenas lo veamos, le confirmo por aquí. ¡Gracias!")
    return {"cliente_id": ficha.cliente_id, "celular": ficha.movil, "texto": texto, "imagen": YAPE_QR,
            "monto": p["precio"], "codigo": codigo_pago(ficha), "vence": ficha.pagado_hasta}


def identificar(fichas: list[Ficha], *, codigo: str = "", celular: str = "", nombre: str = "") -> list[Ficha]:
    """¿Qué doctor pagó? Por su código de pago, por el celular con que yapeó o por su nombre y apellido.

    Devuelve los que calzan: uno = listo; varios = que una persona elija; ninguno = revisar a mano.
    """
    from .libreta import mismo_nombre_completo
    if codigo:
        c = codigo.strip().upper()
        hallados = [f for f in fichas if codigo_pago(f) == c]
        if hallados:
            return hallados
    digitos = "".join(ch for ch in celular if ch.isdigit())[-9:]
    if len(digitos) >= 3:   # Yape a veces muestra solo los últimos dígitos
        hallados = [f for f in fichas if (f.movil or "").endswith(digitos) or
                    any(n.endswith(digitos) for n in f.contactos.values() if f.contactos)]
        if len(hallados) == 1 or (hallados and not nombre):
            return hallados
        if hallados and nombre:
            return [f for f in hallados if mismo_nombre_completo(f.nombre, nombre)] or hallados
    if nombre:
        return [f for f in fichas if f.nombre and mismo_nombre_completo(f.nombre, nombre)]
    return []
