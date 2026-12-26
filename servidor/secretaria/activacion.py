"""Pago → código de activación → 7 días de prueba con devolución → desafiliarse (Héctor 25-dic).

  1. El vendedor muestra la demo y registra al cliente (plan «por_pagar»: todavía no atiende nada).
  2. El cliente yapea su mes. Apenas el pago se confirma (cruce del Yape o a mano) se genera SOLO un código
     de activación y le llega a SU WhatsApp. El vendedor no lo ve.
  3. Lo escribe en la app (o se lo manda a su secretaria por WhatsApp) y se activa. Ahí empiezan a correr
     7 días de prueba + los 30 días que pagó. Los minutos del plan son uno solo para todo ese tramo.
  4. «Desafiliarme»: dentro de los 7 días se apaga al instante y se le devuelve su mes adelantado (la
     activación asistida de S/50 no: es la compra de la aplicación); después, no se le cobra más y sigue atendiendo hasta el último día pagado.

La devolución la yapea una persona de la empresa: aquí solo queda anotada como pendiente.
La comisión del vendedor nace al ACTIVARSE (no al pagar) y se borra si hay devolución.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta

from app.config import config

from . import cobro, comisiones, legal
from .modelos import INSCRIPCION, PLANES, Ficha

DIAS_GARANTIA = 7
LETRAS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"     # sin 0/O ni 1/I/L: se dicta y se copia sin confusión
_CODIGO = re.compile(rf"\b([{LETRAS}]{{4}})[\s-]?([{LETRAS}]{{4}})\b")
QUITAR_DESVIO = "Para que sus llamadas ya no pasen a la secretaria, marque ##004# y llame."


def por_pagar(ficha: Ficha) -> bool:
    """Registrado pero apagado: no ha pagado, pagó y no activó, o se desafilió."""
    return bool(PLANES.get(ficha.plan, {}).get("por_pagar"))


# ---------------- el código ----------------

def _huella(cliente_id: str, codigo: str) -> str:
    clave = config.app_pimienta or config.api_token or "secretaria-vip"
    return hmac.new(clave.encode(), f"activar:{cliente_id}:{codigo}".encode(), hashlib.sha256).hexdigest()


def leer_codigo(texto: str) -> str:
    """'mi código es abcd-efgh' → 'ABCDEFGH'; '' si no hay ninguno."""
    m = _CODIGO.search((texto or "").upper())
    return m.group(1) + m.group(2) if m else ""


def _con_guion(codigo: str) -> str:
    return f"{codigo[:4]}-{codigo[4:]}"


async def enviar_codigo(lib, avisos, ficha: Ficha) -> str:
    """Código nuevo al WhatsApp del cliente (el anterior deja de servir). Aquí solo se guarda su huella."""
    if not ficha.por_activar:
        raise ValueError("Ese cliente no tiene un pago esperando activación")
    while True:
        codigo = "".join(secrets.choice(LETRAS) for _ in range(8))
        if re.search(r"\d", codigo):         # siempre con un número: así no se confunde con una palabra
            break
    ficha.por_activar = {**ficha.por_activar, "huella": _huella(ficha.cliente_id, codigo)}
    await lib.guardar_ficha(ficha)
    enlace = f"{config.secretaria_url_publica.rstrip('/')}/app/descargar" if config.secretaria_url_publica else ""
    texto = (f"✅ {cobro.trato_tarjeta(ficha)}, recibimos su pago de {_soles(ficha.por_activar['monto'])}.\n"
             f"🔑 Su código de activación: *{_con_guion(codigo)}*\n"
             + (f"1️⃣ Descargue la app: {enlace}\n2️⃣ Toque «Tengo un código de activación» y escríbalo.\n" if enlace else
                "Escríbalo en la app, en «Tengo un código de activación».\n")
             + "También puede mandarme el código por aquí mismo y la activo.\n"
             f"Al activarla confirma que leyó y acepta estos documentos:\n{legal.enlaces()}\n"
             f"Desde que la active tiene {DIAS_GARANTIA} días de prueba: si no le gusta, se desafilia y le "
             f"devolvemos {_soles(_sin_inscripcion(ficha.por_activar))}{cobro.AVISO_DEVOLUCION}. No comparta este código.")
    await avisos.enviar("secretaria_codigo_activacion", {
        "cliente_id": ficha.cliente_id, "celular": ficha.movil, "codigo": _con_guion(codigo), "texto": texto})
    return _con_guion(codigo)


async def anotar_pago(lib, avisos, ficha: Ficha, plan: str, monto: float, ahora: datetime,
                      inscripcion: float = 0.0) -> dict:
    """Pagó su primer mes (o vuelve después de desafiliarse): se genera el código. Aún no se activa nada."""
    antes = ficha.por_activar or {}
    ficha.por_activar = {"plan": plan, "monto": round(monto + float(antes.get("monto", 0)), 2),
                         "meses": int(antes.get("meses", 0)) + 1, "fecha": ahora.isoformat(),
                         "inscripcion": round(inscripcion + float(antes.get("inscripcion", 0)), 2),
                         # venta por la que el vendedor aún no ganó: esta, o la de quien se arrepintió y volvió
                         "venta": inscripcion or antes.get("venta") or (ficha.desafiliacion or {}).get("venta", 0)}
    if inscripcion:
        ficha.inscripcion = ahora.isoformat()
    ficha.ultimo_pago = {"monto": monto, "recarga": ""}
    await enviar_codigo(lib, avisos, ficha)
    if ficha.vendedor:
        from .pagos import nombre_vendedor
        v = await lib.vendedor(ficha.vendedor)
        if v:
            await avisos.enviar("secretaria_vendedor_pago", {"codigo": v.codigo, "celular": v.celular, "texto": (
                f"💼 {nombre_vendedor(v)}, {cobro.trato_tarjeta(ficha)} ya pagó {_soles(monto)}. Su código de "
                "activación le llegó a su WhatsApp: ayúdele a instalar la app y activarla. Su comisión se anota "
                "cuando el cliente la active.")})
    return {"ok": True, "plan": plan, "pagado_hasta": "", "por_activar": True, "comisiones": [],
            "al_doctor": f"✅ {cobro.trato_tarjeta(ficha)}, recibimos su pago de {_soles(monto)}. Le acabo de mandar "
                         "su código de activación."}


def codigo_correcto(ficha: Ficha, codigo: str) -> bool:
    huella = (ficha.por_activar or {}).get("huella", "")
    limpio = leer_codigo(codigo)
    return bool(huella and limpio) and hmac.compare_digest(huella, _huella(ficha.cliente_id, limpio))


async def activar(lib, avisos, ficha: Ficha, codigo: str, ahora: datetime) -> bool:
    """Código correcto → empieza la prueba de 7 días + su mes. Sirve una sola vez."""
    if not codigo_correcto(ficha, codigo):
        return False
    pago = ficha.por_activar
    primera = not ficha.activada        # los 7 días con devolución se dan una sola vez por persona
    ficha.por_activar = {}
    ficha.plan = pago["plan"]
    dias = cobro.DIAS_PERIODO * int(pago.get("meses", 1))
    if primera:
        fin = ahora + timedelta(days=DIAS_GARANTIA)
        ficha.garantia_hasta, ficha.garantia_monto = fin.isoformat(), _sin_inscripcion(pago)
        ficha.pagado_hasta = (fin.date() + timedelta(days=dias)).isoformat()
        ficha.primer_periodo = ahora.isoformat() if dias == cobro.DIAS_PERIODO else ""
    else:
        ficha.pagado_hasta = (ahora.date() + timedelta(days=dias)).isoformat()
        ficha.primer_periodo = ""
    ficha.activada = ahora.isoformat()
    ficha.desafiliacion = {k: v for k, v in ficha.desafiliacion.items() if k != "venta"} \
        if devolucion_pendiente(ficha) else {}
    await lib.guardar_ficha(ficha)
    movs = comisiones.calcular(ficha, ficha.plan, pago["monto"], float(pago.get("venta", 0)), ahora)
    await lib.registrar_movimientos(movs)
    from . import bienvenida
    from .aviso_voz import vocativo
    from .pagos import avisar_vendedor
    await avisos.enviar("secretaria_bienvenida", bienvenida.mensaje(
        ficha, config.secretaria_numero or "", vocativo(ficha, inicio=False)))
    await avisar_vendedor(lib, avisos, ficha, movs, "activó su Secretaria VIP, que pagó a", pago["monto"])
    return True


# ---------------- desafiliarse ----------------

def en_garantia(ficha: Ficha, ahora: datetime) -> bool:
    return bool(ficha.garantia_hasta) and not por_pagar(ficha) \
        and ahora < datetime.fromisoformat(ficha.garantia_hasta)


def _sin_inscripcion(pago: dict) -> float:
    return round(float(pago.get("monto", 0)) - float(pago.get("inscripcion", 0)), 2)


def por_devolver(ficha: Ficha, ahora: datetime) -> float:
    """Cuánto se le devolvería si se desafilia en este momento: su mes adelantado. La activación asistida no se
    devuelve (Héctor 25-dic: es la compra de la aplicación)."""
    if por_pagar(ficha):      # pagó y todavía no activa: también se le devuelve su mes
        return _sin_inscripcion(ficha.por_activar or {})
    return float(ficha.garantia_monto) if en_garantia(ficha, ahora) else 0.0


def devolucion_pendiente(ficha: Ficha) -> float:
    d = ficha.desafiliacion or {}
    return float(d.get("devolucion", 0)) if not d.get("devuelto") else 0.0


def pregunta(ficha: Ficha, ahora: datetime) -> str:
    """Lo que se le dice ANTES de confirmar: qué pasa con su dinero y con sus llamadas."""
    monto = por_devolver(ficha, ahora)
    if monto:
        return f"Su secretaria se apaga ahora mismo y le devolvemos {_soles(monto)}{cobro.AVISO_DEVOLUCION} por Yape."
    if ficha.pagado_hasta and ficha.pagado_hasta >= ahora.date().isoformat():
        return (f"Ya pasaron los {DIAS_GARANTIA} días de prueba, así que este mes no se devuelve. No le cobramos más "
                f"y su secretaria sigue atendiendo hasta el {_dia(ficha.pagado_hasta)}.")
    return "Su secretaria se apaga ahora mismo."


async def desafiliar(lib, avisos, ficha: Ficha, ahora: datetime, motivo: str = "", por_chat: bool = False) -> dict:
    """Se puede llamar dos veces sin problema: la segunda no cambia nada.
    por_chat: lo pidió por WhatsApp y la respuesta va en ese chat, así que no se le manda además el aviso."""
    motivo = " ".join((motivo or "").split())[:300]
    monto = por_devolver(ficha, ahora)
    con_comision = en_garantia(ficha, ahora)     # si aún no la activaba, esa venta todavía no generó comisión
    ya = ficha.desafiliacion or {}
    venta = float((ficha.por_activar or {}).get("venta", 0))
    if por_pagar(ficha) and not monto:
        return {"ok": True, "devolucion": devolucion_pendiente(ficha), "hasta": "",
                "texto": "Su Secretaria VIP ya está apagada. " + QUITAR_DESVIO}
    if not monto and ya.get("hasta"):
        return {"ok": True, "devolucion": 0.0, "hasta": ya["hasta"],
                "texto": f"Ya está desafiliado: no se le cobra más. Atiende hasta el {_dia(ya['hasta'])}."}
    if not monto and ficha.pagado_hasta and ficha.pagado_hasta >= ahora.date().isoformat():
        ficha.desafiliacion = {**ya, "fecha": ahora.isoformat(), "motivo": motivo, "hasta": ficha.pagado_hasta}
        texto = (f"Listo, ya no le cobraremos. Su secretaria sigue atendiendo hasta el {_dia(ficha.pagado_hasta)}; "
                 "ese día le aviso cómo quitar el desvío. Si cambia de idea, escríbame «pagar».")
    else:
        ficha.desafiliacion = {"fecha": ahora.isoformat(), "motivo": motivo,
                               "devolucion": round(monto + devolucion_pendiente(ficha), 2), "devuelto": ""}
        _apagar(ficha)
        texto = "Listo, su Secretaria VIP quedó apagada. " + QUITAR_DESVIO
        if monto:
            texto += f" Le devolveremos {_soles(monto)} de su mes por Yape a este celular y le avisaré cuando esté hecho."
    if monto and con_comision:      # se le devuelve su dinero: esa venta no paga comisión
        quitadas = await lib.anular_comisiones(ficha.cliente_id)
        venta = INSCRIPCION if quitadas and ficha.inscripcion else 0.0
        v = await lib.vendedor(ficha.vendedor) if ficha.vendedor else None
        if v and quitadas:
            from .pagos import nombre_vendedor
            await avisos.enviar("secretaria_vendedor_baja", {"codigo": v.codigo, "celular": v.celular, "texto": (
                f"💼 {nombre_vendedor(v)}, {cobro.trato_tarjeta(ficha)} se desafilió dentro de los {DIAS_GARANTIA} días "
                "y se le devuelve su mes, así que esa comisión ya no va. Si vuelve y se queda, la gana.")})
    if monto and venta:
        ficha.desafiliacion["venta"] = venta
    await lib.guardar_ficha(ficha)
    if not por_chat:
        await avisos.enviar("secretaria_desafiliado", {"cliente_id": ficha.cliente_id, "celular": ficha.movil,
                                                       "texto": "👋 " + texto})
    porque = f" Motivo: «{motivo}»." if motivo else ""
    await avisos.enviar("secretaria_baja", {"devolucion": monto, "texto": (
        f"👋 {ficha.nombre or ficha.negocio} ({ficha.movil}) se desafilió.{porque}"
        + (f" 💸 HAY QUE DEVOLVERLE {_soles(monto)} por Yape; después, márquelo como devuelto." if monto else
           " No hay devolución."))})
    return {"ok": True, "devolucion": monto, "hasta": ficha.desafiliacion.get("hasta", ""), "texto": texto}


def _apagar(ficha: Ficha) -> None:
    ficha.plan = "por_pagar"
    ficha.pagado_hasta = ficha.primer_periodo = ficha.garantia_hasta = ""
    ficha.garantia_monto = 0.0
    ficha.por_activar = {}


async def cerrar_si_termino(lib, avisos, ficha: Ficha, ahora: datetime) -> bool:
    """El que se desafilió después de los 7 días: al terminar lo pagado se apaga y se le recuerda el desvío."""
    hasta = (ficha.desafiliacion or {}).get("hasta", "")
    if not hasta or por_pagar(ficha) or ahora.date().isoformat() <= hasta:
        return False
    _apagar(ficha)
    ficha.desafiliacion = {k: v for k, v in ficha.desafiliacion.items() if k != "hasta"}
    await lib.guardar_ficha(ficha)
    await avisos.enviar("secretaria_fin_servicio", {"cliente_id": ficha.cliente_id, "celular": ficha.movil, "texto": (
        f"👋 Ayer terminó su mes de Secretaria VIP. {QUITAR_DESVIO} Gracias por habernos probado; si quiere volver, "
        "escríbame «pagar».")})
    return True


async def marcar_devuelto(lib, avisos, ficha: Ficha, operacion: str, ahora: datetime) -> float:
    """La persona de la empresa ya le yapeó: se anota y se le avisa al cliente."""
    monto = devolucion_pendiente(ficha)
    if not monto:
        raise ValueError("Ese cliente no tiene devoluciones pendientes")
    # Sale de la caja con signo menos: la suma de secretaria_pagos es lo que de verdad quedó.
    if await lib.registrar_pago(ficha.cliente_id, "devolucion", -monto, ahora, [],
                                f"dev-{operacion}" if operacion else "") is False:
        raise ValueError("Ese número de operación ya se usó en otra devolución")
    ficha.desafiliacion = {**ficha.desafiliacion, "devuelto": ahora.isoformat(), "operacion": operacion}
    await lib.guardar_ficha(ficha)
    await avisos.enviar("secretaria_devolucion_hecha", {"cliente_id": ficha.cliente_id, "celular": ficha.movil,
                        "texto": f"💸 Le devolvimos {_soles(monto)} por Yape. Gracias por probar Secretaria VIP."})
    return monto


# ---------------- cómo va cada cliente (la app y el vendedor) ----------------

def estado(ficha: Ficha, ahora: datetime) -> dict:
    base = {"plan": ficha.plan, "devolucion": devolucion_pendiente(ficha), "garantia_hasta": "", "dias_prueba": 0,
            "pagado_hasta": ficha.pagado_hasta, "si_se_va": pregunta(ficha, ahora)}
    if por_pagar(ficha):
        if ficha.por_activar:
            return {**base, "fase": "por_activar", "texto": "Pagó. Falta activarla con el código de su WhatsApp."}
        if ficha.desafiliacion:
            extra = f" Devolución pendiente: {_soles(base['devolucion'])}." if base["devolucion"] else ""
            return {**base, "fase": "desafiliado", "texto": "Desafiliado." + extra}
        return {**base, "fase": "por_pagar", "texto": "Falta su pago."}
    if en_garantia(ficha, ahora):
        fin = datetime.fromisoformat(ficha.garantia_hasta)
        faltan = max(1, -(-int((fin - ahora).total_seconds()) // 86400))
        return {**base, "fase": "garantia", "garantia_hasta": fin.date().isoformat(), "dias_prueba": faltan,
                "texto": f"En prueba: {'le queda' if faltan == 1 else 'le quedan'} {faltan} "
                         f"{'día' if faltan == 1 else 'días'} para desafiliarse y recuperar su mes."}
    if (ficha.desafiliacion or {}).get("hasta"):
        return {**base, "fase": "se_va", "texto": f"Desafiliado: atiende hasta el {_dia(ficha.pagado_hasta)}."}
    if cobro.vencido(ficha, ahora.date()):
        return {**base, "fase": "vencido", "texto": f"Venció el {_dia(ficha.pagado_hasta)}."}
    return {**base, "fase": "activo",
            "texto": f"Activa hasta el {_dia(ficha.pagado_hasta)}." if ficha.pagado_hasta else "Activa."}


def _dia(iso: str) -> str:
    a, m, d = iso[:10].split("-")
    return f"{d}/{m}"


def _soles(x: float) -> str:
    from .minutos import soles
    return soles(x)
