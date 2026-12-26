"""Un pago confirmado (por el cruce de Yape o a mano): activa el mes o la recarga, calcula las
comisiones y avisa al doctor y a su vendedor."""

from __future__ import annotations

from datetime import date, datetime

from . import cobro, comisiones, minutos
from .modelos import Ficha


def nombre_vendedor(v) -> str:
    return f"{v.trato.capitalize()} {v.nombre}".strip() if v.trato else v.nombre


class PagoRepetido(Exception):
    """Ese n.º de operación ya estaba registrado: no se activa ni se paga comisión otra vez."""


async def avisar_vendedor(lib, avisos, ficha: Ficha, movs: list, que: str, monto: float) -> None:
    """'Señorita María del Pilar, su doctor Juan Guevara ha cancelado S/129,90. Ganó S/40,00…'"""
    if not movs:
        return
    v = await lib.vendedor(ficha.vendedor)
    pendiente = [m for m in await lib.movimientos_de(ficha.vendedor) if not m.pagada]
    gano = " y ".join(f"{minutos.soles(m.monto)} por {'esta venta' if m.tipo == 'bono' else 'la renovación'} "
                      f"(se paga el {comisiones.dia_de_pago(m.pagar_desde):%d/%m})" for m in movs)
    doctor = ficha.profesional or ficha.nombre or ficha.negocio
    for art in ("el ", "la "):      # "la doctora Ana Ríos" → "su doctora Ana Ríos"
        doctor = doctor.removeprefix(art)
    if not ficha.tratamiento or ficha.tratamiento == "nombre":
        doctor = f"cliente {ficha.nombre or doctor}"
    texto = (f"💼 {nombre_vendedor(v) if v else ficha.vendedor}, su {doctor} {que} {minutos.soles(monto)}. "
             f"Ganó {gano}. Lleva acumulado por cobrar: {minutos.soles(sum(m.monto for m in pendiente))}.")
    await avisos.enviar("secretaria_comision", {"codigo": ficha.vendedor, "celular": v.celular if v else "",
                                                "texto": texto})


async def aplicar_pago(lib, avisos, ficha: Ficha, *, plan: str = "", recarga: str = "", monto: float,
                       operacion: str = "", ahora: datetime) -> dict:
    from . import activacion
    if activacion.por_pagar(ficha):   # todavía no la activa: el pago genera su código (Héctor 25-dic)
        if recarga:
            raise ValueError("Primero tiene que activar su plan; después puede recargar")
        insc = cobro.inscripcion_en(ficha, plan, monto)
        if await lib.registrar_pago(ficha.cliente_id, plan, monto, ahora, [], operacion, inscripcion=insc) is False:
            raise PagoRepetido(operacion)
        return await activacion.anotar_pago(lib, avisos, ficha, plan, monto, ahora, insc)
    insc = 0.0 if recarga else cobro.inscripcion_en(ficha, plan, monto)
    movs = comisiones.calcular(ficha, plan, monto, insc, ahora, recarga=bool(recarga))
    if await lib.registrar_pago(ficha.cliente_id, "recarga_" + recarga if recarga else plan, monto, ahora, movs,
                                operacion, inscripcion=insc) is False:
        raise PagoRepetido(operacion)
    from .aviso_voz import vocativo
    from .modelos import PLANES, RECARGAS
    trato = vocativo(ficha)
    if activacion.en_garantia(ficha, ahora):   # si se desafilia en estos días, esto también se le devuelve
        ficha.garantia_monto = round(ficha.garantia_monto + monto, 2)
    if recarga:
        s = await minutos.recargar(lib, ficha, recarga)
        al_doctor = (f"✅ {trato}, pago recibido: {minutos.soles(monto)}. Le sumé {RECARGAS[recarga]['minutos']} "
                     f"minutos; ahora tiene {minutos.decir_tiempo(s.queda_s)}"
                     + (f" hasta el {date.fromisoformat(ficha.pagado_hasta).strftime('%d/%m')}." if ficha.pagado_hasta else "."))
    else:
        cambia = ficha.plan != plan and not PLANES.get(ficha.plan, {}).get("prueba")
        ficha.plan = plan
        if insc:
            ficha.inscripcion = ahora.isoformat()
        if cambia:   # subió (o bajó) de plan: el nuevo corre 30 días desde hoy, con sus minutos completos
            ficha.pagado_hasta = ficha.primer_periodo = ""
        ficha.pagado_hasta = cobro.siguiente_vencimiento(ficha, ahora)
        if not activacion.devolucion_pendiente(ficha):
            ficha.desafiliacion = {}         # se había desafiliado y volvió a pagar: sigue con nosotros
        await lib.guardar_ficha(ficha)
        hasta = date.fromisoformat(ficha.pagado_hasta).strftime("%d/%m/%Y")
        mins = PLANES[plan]["minutos"]
        activa = "Su secretario personal queda activo" if ficha.asistente == "m" else "Su secretaria personal queda activa"
        al_doctor = (f"✅ {trato}, pago recibido: {minutos.soles(monto)}. {activa} "
                     f"30 días, hasta el {hasta}, con {mins} minutos para atender sus llamadas.")
    ficha.ultimo_pago = {"monto": monto, "recarga": recarga}
    await lib.guardar_ficha(ficha)
    await avisos.enviar("secretaria_pago_recibido", {
        "cliente_id": ficha.cliente_id, "celular": ficha.movil, "texto": al_doctor,
        "imagen": f"/secretaria/pago/{ficha.cliente_id}/confirmacion.png"})   # n8n la baja con su token
    await avisar_vendedor(lib, avisos, ficha, movs, "hizo una recarga de" if recarga else "ha cancelado", monto)
    return {"ok": True, "plan": ficha.plan, "pagado_hasta": ficha.pagado_hasta, "al_doctor": al_doctor,
            "comisiones": [{"tipo": m.tipo, "monto": m.monto, "se_paga": comisiones.dia_de_pago(m.pagar_desde).isoformat()} for m in movs]}
