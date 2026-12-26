"""Resumen diario y agenda de la mañana, por WhatsApp.

- hora_agenda (09:00): citas de hoy, todo lo que el jefe debe hacer hoy (con hora), recados pendientes.
- hora_resumen (20:00): quién llamó, a qué hora, qué pasó; citas y pendientes de mañana; minutos.
- Recordatorios (Héctor 15-dic): 10 min antes de una llamada que debe hacer, 1 hora antes de ir a un
  lugar (tráfico), 30 min antes de otra cosa. Pasada la hora, el pendiente se borra solo de la cola.
- Cada recordatorio, la agenda de la mañana y el resumen de la noche descuentan minutos
  (SEGUNDOS_RECORDATORIO) y salen en el resumen. Héctor 15-dic: todo se cobra.
"""

from __future__ import annotations

import asyncio
import os
from datetime import date, datetime, timedelta

from loguru import logger

from .asistente import su_secretaria
from . import cobro, minutos
from .agenda import a_las as agenda_a_las, decir_dia
from .aviso_voz import vocativo
from .libreta import LIMA
from .minutos import decir_tiempo
from .modelos import Ficha, Tarea

ICONO = {"directo": "📲", "secretaria": "🗣️", "buzon": "📼", "jefe": "👔", "spam": "🚫", "recordatorio": "⏰"}
ICONO_TAREA = {"llamar": "📞", "ir": "🚗", "hacer": "✅"}


def _linea_tarea(t: Tarea) -> str:
    hora = f"{t.hora} " if t.hora else ""
    return f"{ICONO_TAREA.get(t.tipo, '⏰')} {hora}{t.texto}" + (f" — {t.lugar}" if t.lugar else "")


def _orden_tarea(t: Tarea):
    return (t.fecha, t.hora or "99:99")


def _hora(t: datetime) -> str:
    return t.astimezone(LIMA).strftime("%H:%M")


async def _citas_del_dia(libreta, ficha: Ficha, d: date):
    inicio = datetime.combine(d, datetime.min.time(), LIMA)
    return sorted(await libreta.citas_entre(ficha.cliente_id, inicio, inicio + timedelta(days=1)),
                  key=lambda c: c.inicio)


async def agenda_de_hoy(libreta, ficha: Ficha, hoy: date) -> str:
    citas = await _citas_del_dia(libreta, ficha, hoy)
    tareas = sorted(await libreta.tareas_entre(ficha.cliente_id, hoy, hoy), key=_orden_tarea)
    recados = await libreta.recados(ficha.cliente_id)
    trato = vocativo(ficha, inicio=False)
    from . import cumpleanos, recordatorios as rec
    pagos = []
    if ficha.activa("pagos"):
        pagos = rec.lineas_de_hoy(ficha.pagos_mes, hoy) + [x for x in (rec.falta_fecha(ficha),
                                                                         rec.pregunta_de_hoy(ficha, hoy)) if x]
        if ficha.bloque_preguntado:
            await libreta.guardar_ficha(ficha)     # recuerda qué bloque le preguntó hoy
    pagos += cumpleanos.lineas_de_hoy(ficha.cumpleanos, hoy) if ficha.activa("cumpleanos") else []
    if not (citas or tareas):
        return (f"☀️ Buenos días, {trato}. Hoy {decir_dia(hoy)} no tiene compromisos ni llamadas pendientes."
                + ("\n" + "\n".join(pagos) if pagos else ""))
    lineas = [f"☀️ Buenos días, {trato}. Su agenda de hoy {decir_dia(hoy)}, compromisos y llamadas pendientes:"]
    # Citas y pendientes juntos, en orden de hora.
    items = [(_hora(c.inicio), f"🗓️ {_hora(c.inicio)} cita con {c.nombre}" + (f" — {c.motivo}" if c.motivo else ""))
             for c in citas] + [(t.hora or "99:99", _linea_tarea(t)) for t in tareas]
    lineas += [txt for _, txt in sorted(items, key=lambda x: x[0])] + pagos
    from . import referidos   # reunión con amigos o familia: que me recomiende (Héctor 23:37)
    social = next((t.texto for t in tareas if referidos.es_social(t.texto)), None) or next(
        (c.motivo for c in citas if referidos.es_social(c.motivo)), None)
    if social:
        lineas.append(referidos.sugerencia_social(ficha, social))
    if any(t.hora for t in tareas):
        lineas.append("Le recuerdo cada cosa por aquí antes de la hora.")
    if recados:
        lineas.append(f"📝 {len(recados)} recado(s) esperando que llamen.")
    return "\n".join(lineas)


async def resumen_del_dia(libreta, ficha: Ficha, hoy: date) -> str:
    llamadas = await libreta.llamadas_del_dia(ficha.cliente_id, hoy)
    spam = [x for x in llamadas if x.accion == "spam"]
    reales = [x for x in llamadas if x.accion not in ("spam", "recordatorio")]
    lineas = [f"📋 Resumen de hoy {decir_dia(hoy)}: {len(reales)} llamada(s)"
              + (f" y {len(spam)} robot(s)/spam colgados por el portero" if spam else "") + "."]
    for x in reales:
        # Todo sale a nombre propio; el número solo si la persona no dijo su nombre.
        quien = x.nombre or (f"{x.numero} (no dijo su nombre)" if x.numero else "número oculto")
        lineas.append(f"{ICONO.get(x.accion, '•')} {_hora(x.hora)} {quien}" + (" ❗URGENTE" if x.urgente else "")
                      + (f" — {x.detalle}" if x.detalle else ""))
    manana = hoy + timedelta(days=1)
    citas = await _citas_del_dia(libreta, ficha, manana)
    tareas = await libreta.tareas_entre(ficha.cliente_id, manana, manana)
    if citas or tareas:
        lineas.append(f"\nMañana {decir_dia(manana)}:")
        lineas += [f"🗓️ {_hora(c.inicio)} {c.nombre}" for c in citas]
        lineas += [_linea_tarea(t) for t in sorted(tareas, key=_orden_tarea)]
    pend = await libreta.recados(ficha.cliente_id)
    if pend:
        lineas.append("\n📝 Recados sin entregar: " + "; ".join(r.para_nombre for r in pend))
    return "\n".join(lineas)   # los minutos van aparte (Héctor 15-dic: el resumen es solo llamadas y mensajes)


SIN_COSTO = {"configuracion": "configuración por voz", "spam": "robot(s)/spam colgados", "directo": "pase(s) directo(s)", "buzon": "mensaje(s) en el buzón"}


def linea_saldo(ficha: Ficha, s) -> str:
    """'Su plan: 3 min 10 s de 45 min (hasta el 21/01). Le quedan 41 min 50 s.' o por qué está en buzón."""
    ahora = datetime.now(LIMA)
    fin = cobro.fin_prueba(ficha)
    if ficha.prueba_vencida(ahora):
        return "Su prueba gratis terminó: las llamadas van a su buzón. Elija su plan: «plan 59», «plan 75», «plan 79», «plan 99» o «ilimitado»."
    if cobro.vencido(ficha, ahora.date()):
        return "Su mes venció: las llamadas van a su buzón hasta que llegue su Yape."
    hasta = f" (prueba gratis hasta el {fin.strftime('%d/%m')})" if fin else \
        f" (hasta el {date.fromisoformat(ficha.pagado_hasta).strftime('%d/%m')})" if ficha.pagado_hasta else ""
    return f"Su plan: {decir_tiempo(s.usados_s)} de {s.plan_s // 60} min{hasta}. Le quedan {decir_tiempo(s.queda_s)}."


async def cuenta_de_minutos(libreta, ficha: Ficha, llamadas_hoy) -> str:
    """Transparencia (Héctor 15-dic): en qué se gastaron los minutos de hoy y cuánto queda del plan."""
    hoy_s = sum(x.segundos for x in llamadas_hoy)
    recordatorios = [x for x in llamadas_hoy if x.accion == "recordatorio"]
    con_costo = [x for x in llamadas_hoy if x.segundos and x.accion != "recordatorio"]
    gratis: dict[str, int] = {}
    for x in llamadas_hoy:
        if not x.segundos:
            clave = "configuracion" if x.accion == "jefe" and "configur" in (x.detalle or "") else \
                x.accion if x.accion in SIN_COSTO else "corta"
            gratis[clave] = gratis.get(clave, 0) + 1
    s = await minutos.saldo(libreta, ficha)
    detalle = [f"• {_hora(x.hora)} {x.nombre or x.numero or 'número oculto'}: {decir_tiempo(x.segundos)}"
               for x in llamadas_hoy if x.segundos]
    lineas = [f"⏱️ Sus minutos: hoy usó {decir_tiempo(hoy_s)} en {len(con_costo)} llamada(s) atendida(s) por la secretaria"
              + (f" y {len(recordatorios)} recordatorio(s) por WhatsApp "
                 f"({decir_tiempo(sum(x.segundos for x in recordatorios))})" if recordatorios else "") + ".",
              linea_saldo(ficha, s)]
    if gratis:
        textos = [f"{n} {SIN_COSTO.get(k, 'llamada(s) de menos de 15 s')}" for k, n in gratis.items()]
        lineas.append("Sin costo para usted: " + ", ".join(textos) + ".")
    return "\n".join(lineas[:1] + detalle + lineas[1:])


async def resumen_del_aviso(libreta, ficha: Ficha, desde: datetime, hasta: datetime) -> str:
    """'Mientras estabas en el avión te llamaron: ...'"""
    llamadas = []
    d = desde.date()
    while d <= hasta.date():
        llamadas += [x for x in await libreta.llamadas_del_dia(ficha.cliente_id, d) if desde <= x.hora <= hasta]
        d += timedelta(days=1)
    reales = [x for x in llamadas if x.accion not in ("spam", "jefe", "recordatorio")]
    if not reales:
        return f"✈️ Su aviso («{ficha.aviso_del_dia}») terminó. Nadie llamó mientras tanto."
    lineas = [f"✈️ Su aviso terminó. Mientras tanto llamaron {len(reales)} persona(s), y a todas les dije: "
              f"«{ficha.aviso_del_dia}»."]
    for x in reales:
        quien = x.nombre or (f"{x.numero} (no dijo su nombre)" if x.numero else "número oculto")
        lineas.append(f"• {_hora(x.hora)} {quien}" + (" ❗URGENTE" if x.urgente else "")
                      + (f" — {x.detalle}" if x.detalle else ""))
    return "\n".join(lineas)


def texto_recordatorio(ficha: Ficha, t: Tarea) -> str:
    """'⏰ Doctor, recuerde llamar a la señora Carmen Suárez a las 3 de la tarde.'"""
    m = t.momento()
    a_las = agenda_a_las(m) if m else "hoy"
    trato = vocativo(ficha)
    if t.tipo == "ir":
        donde = f" en {t.lugar}" if t.lugar else ""
        que = f"que {t.texto}" if t.texto.lower().startswith("ir ") else t.texto
        return f"🗓️ {trato}, tiene {que}{donde} {a_las}."
    if t.tipo == "llamar":
        texto = t.texto if t.texto.lower().startswith("llamar") else f"llamar: {t.texto}"
        return f"📞 {trato}, recuerde {texto[:1].lower() + texto[1:]} {a_las}."
    return f"⏰ {trato}, recuerde: {t.texto} {a_las}."


async def _enviar_cobrando(libreta, avisos, f: Ficha, evento: str, datos: dict, ahora: datetime) -> None:
    """Héctor 15-dic: si el cliente no nos escribió en 24 h, WhatsApp cobra la plantilla: se descuenta también."""
    fuera = not ventana_abierta(f, ahora)
    await avisos.enviar(evento, {**datos, "plantilla": fuera})
    s, avisar = await minutos.cobrar_recordatorio(libreta, f, datos["texto"], ahora,
                                                  extra=SEGUNDOS_PLANTILLA_WHATSAPP if fuera else 0)
    if avisar:
        await avisos.enviar("secretaria_minutos", {
            "cliente_id": f.cliente_id, "minutos_quedan": s.queda_s // 60,
            "texto": await minutos.mensaje_minutos_bajos(libreta, f, s, vocativo(f))})


async def recordatorios(libreta, avisos, f: Ficha, ahora: datetime) -> None:
    """Avisa lo que toca (10 min antes de llamar, 1 h antes de ir) y borra lo que ya pasó."""
    for t in await libreta.tareas_entre(f.cliente_id, ahora.date(), ahora.date()):
        if not f.activa("recordatorios"):
            break
        m = t.momento()
        antes = int(f.aviso_minutos.get("llamar" if t.tipo == "llamar" else "compromiso", t.avisar_min))
        if m and not t.avisado and m - timedelta(minutes=antes) <= ahora < m:
            t.avisado = True
            await libreta.guardar_tarea(t)
            await _enviar_cobrando(libreta, avisos, f, "secretaria_recordatorio",
                                   {"cliente_id": f.cliente_id, "texto": texto_recordatorio(f, t)}, ahora)
    await libreta.borrar_tareas_vencidas(f.cliente_id, ahora)


# «¿Necesita dar órdenes?» (Héctor 15-dic, 17:03): a las 9 am, 12 m, 3 pm y 6 pm. Si el cliente nos escribió
# en las últimas 24 h, WhatsApp no cobra y va directo la tarjetita. Si no, a las 9 va solo la PREGUNTA corta
# (plantilla pagada); si responde «sí» se abre la ventana y la tarjetita ya sale gratis; si dice «no», ese día
# no se le manda nada más. Todo descuenta minutos (y la plantilla, lo que cobra WhatsApp).
HORAS_TARJETA_ORDENES = tuple(h.strip() for h in
                              os.getenv("SECRETARIA_HORAS_TARJETA", "09:00,12:00,15:00,18:00").split(",") if h.strip())
# Meta, Perú (vigente 1-oct-2026): utility S/0,0998 por plantilla; a S/0,15 el minuto ≈ 40 s.
SEGUNDOS_PLANTILLA_WHATSAPP = round(0.0998 / 0.15 * 60)
# Botones de respuesta rápida: con un toque, el cliente nos ESCRIBE y la ventana gratis se renueva 24 h.
BOTONES = ["🎙️ Dar órdenes", "👍 Todo bien", "⏱️ Mis minutos"]
# El timbrazo cuelga antes de que salte el desvío por "no contesta" (~20 s) y del buzón del operador.
TIMBRAZO = os.getenv("SECRETARIA_TIMBRAZO", "si").lower() in ("si", "sí", "1", "true")
SEGUNDOS_TIMBRAZO = 8
TEXTO_TARJETA = ("🎙️ Darle órdenes a su secretaria: agende lo que guste o dé las directivas que desea coordinar. "
                 "Mantenga presionado el micrófono y hábleme.")


def ventana_abierta(f: Ficha, ahora: datetime) -> bool:
    try:
        return ahora - datetime.fromisoformat(f.ultimo_mensaje) < timedelta(hours=24)
    except ValueError:
        return False


async def _dio_ordenes_hace_poco(libreta, f: Ficha, ahora: datetime, horas: int = 3) -> bool:
    return any(x.accion == "jefe" or (x.detalle or "").startswith(("lectura de sus órdenes", "pregunta de su secretaria"))
               for x in await libreta.llamadas_desde(f.cliente_id, ahora - timedelta(hours=horas)))


async def enviar_tarjeta_ordenes(libreta, avisos, f: Ficha, ahora: datetime) -> None:
    await avisos.enviar("secretaria_tarjeta_ordenes", {"cliente_id": f.cliente_id, "texto": TEXTO_TARJETA,
                                                       "imagen": f"/secretaria/ordenes/{f.cliente_id}/tarjeta.png",
                                                       "botones": BOTONES})
    await minutos.cobrar_lectura(libreta, f, TEXTO_TARJETA, ahora, "tarjeta «darle órdenes»", segundos=10)


# Héctor 15-dic 22:23: llamadas de coordinación a las 8, 9 y 10 si no nos escribe. Se detienen apenas escribe.
HORAS_LLAMADA = tuple(h.strip() for h in
                      os.getenv("SECRETARIA_HORAS_LLAMADA", "08:00,09:00,10:00").split(",") if h.strip())


def frase_llamada(f: Ficha, n: int) -> str:
    """Lo que dice la secretaria si contesta la llamada n (1, 2, 3)."""
    from .cobro import trato_tarjeta
    from .tarjeta_yape import mayuscula
    trato = vocativo(f)
    if n == 1:
        return (f"{mayuscula(trato_tarjeta(f))}, comuníquese conmigo por WhatsApp diciéndome «hola». "
                "Tengo información y coordinaciones que hacer con usted.")
    if n == 2:
        return (f"{trato}, necesito coordinar con usted sus actividades del día. "
                "Por favor, escríbame «hola» al WhatsApp.")
    return f"{trato}, disculpe que lo moleste, pero escríbame «hola» al WhatsApp. Tengo que coordinar el día con usted."


async def timbrar(libreta, avisos, f: Ficha, ahora: datetime, n: int = 1) -> None:
    """Llamada desde la central. Si contesta, la secretaria dice su frase y cuelga."""
    frase = frase_llamada(f, n)
    await avisos.enviar("secretaria_timbrazo", {"cliente_id": f.cliente_id, "celular": f.movil, "n": n,
                                                "segundos": SEGUNDOS_TIMBRAZO, "si_contesta": frase, "segundo": n > 1})
    await minutos.cobrar_lectura(libreta, f, frase, ahora, f"llamada de coordinación ({n})", segundos=10)


async def llamadas_de_coordinacion(libreta, avisos, f: Ficha, ahora: datetime, enviados: set) -> None:
    """8:00, 9:00 y 10:00: si todavía no nos escribió hoy (ventana cerrada), lo llamamos. Al escribir, para."""
    hhmm = ahora.strftime("%H:%M")
    if not TIMBRAZO or not f.movil or not f.configurada or hhmm not in HORAS_LLAMADA:
        return
    clave = (f.cliente_id, "llamada", ahora.date(), hhmm)
    if clave in enviados:
        return
    enviados.add(clave)
    n = HORAS_LLAMADA.index(hhmm) + 1
    if ventana_abierta(f, ahora) or (await minutos.saldo(libreta, f, ahora)).agotado:
        return
    if n > 1 and f.timbrazo[:10] != ahora.date().isoformat():
        return                     # hoy no hubo la primera (p. ej. ya había escrito): no se insiste
    f.timbrazo = ahora.isoformat()
    await libreta.guardar_ficha(f)
    await timbrar(libreta, avisos, f, ahora, n)


async def tarjeta_ordenes(libreta, avisos, f: Ficha, ahora: datetime, enviados: set) -> None:
    hhmm = ahora.strftime("%H:%M")
    clave = (f.cliente_id, "tarjeta", ahora.date(), hhmm)
    if hhmm not in HORAS_TARJETA_ORDENES or clave in enviados or not f.configurada:
        return
    enviados.add(clave)
    if f.ordenes_no == ahora.date().isoformat() or (await minutos.saldo(libreta, f, ahora)).agotado:
        return
    if await _dio_ordenes_hace_poco(libreta, f, ahora):
        return                                   # ya le dio órdenes hace poco: no hace falta recordarle
    if ventana_abierta(f, ahora):
        return                 # con la ventana abierta lo atiende el «¿cómo vamos?» (respuestas.insistir)
    elif hhmm == HORAS_TARJETA_ORDENES[0] and not TIMBRAZO and not (
            f.activa("agenda_manana") and f.hora_agenda == hhmm and await hay_algo(libreta, f, "agenda", ahora.date())):
        # sin llamadas de coordinación: se pregunta con una plantilla pagada
        from .cobro import trato_tarjeta
        from .tarjeta_yape import mayuscula
        texto = f"{mayuscula(trato_tarjeta(f))}, ¿necesita dar órdenes a {su_secretaria(f)}? Responda «sí» o «no»."
        await avisos.enviar("secretaria_pregunta_ordenes", {"cliente_id": f.cliente_id, "texto": texto,
                                                            "botones": ["Sí", "No"]})
        await minutos.cobrar_lectura(libreta, f, texto, ahora, "pregunta «¿necesita dar órdenes?»",
                                     segundos=10 + SEGUNDOS_PLANTILLA_WHATSAPP)


HORA_PAGO_VENDEDORES = "09:00"


async def hay_algo(libreta, f: Ficha, clase: str, hoy: date) -> bool:
    """Agenda solo si hay citas o pendientes hoy; resumen solo si hubo llamadas o hay algo mañana."""
    dia = hoy if clase == "agenda" else hoy + timedelta(days=1)
    if await _citas_del_dia(libreta, f, dia) or await libreta.tareas_entre(f.cliente_id, dia, dia):
        return True
    from . import recordatorios as rec
    if clase == "agenda" and f.activa("pagos") and (rec.lineas_de_hoy(f.pagos_mes, dia) or f.pagos_sin_fecha
                                                    or (f.modo_recordatorios == "pocos" and f.bloques_pendientes)):
        return True
    from . import cumpleanos
    if clase == "agenda" and f.activa("cumpleanos") and cumpleanos.lineas_de_hoy(f.cumpleanos, dia):
        return True
    if clase == "agenda":
        return False
    return any(x.accion != "recordatorio" for x in await libreta.llamadas_del_dia(f.cliente_id, hoy))


async def por_pagar_a_vendedores(libreta, hoy: date) -> str:
    """Para la empresa, el 15 y el 30: a quién yapearle (ventas con 8 días, renovaciones con 15 días ya cumplidos)."""
    from .comisiones import cancelados, por_pagar
    from .pagos import nombre_vendedor
    lineas = []
    for v in await libreta.todos_los_vendedores():
        todos = await libreta.movimientos_de(v.codigo)
        movs = por_pagar(todos, hoy, await cancelados(libreta, todos))
        if movs:
            total = sum(m.monto for m in movs)
            lineas.append(f"• {nombre_vendedor(v)} ({v.codigo}, {v.celular or 'sin celular'}): "
                          f"{minutos.soles(total)} ({len(movs)} comisión(es))")
    if not lineas:
        return ""
    return ("💼 Hoy toca yapear a los vendedores:\n" + "\n".join(lineas)
            + "\nDespués de yapear, márquelo como pagado (liquidar) y al vendedor le llega su aviso.")


async def revisar(libreta, avisos, ahora: datetime, enviados: set) -> None:
    """Corre cada minuto: recordatorios, agenda de la mañana y resumen de la noche (una vez por día).

    También apaga los avisos que vencieron ("aterrizo a las 9") y manda quién llamó mientras tanto;
    los avisos sin hora se apagan al terminar el día.
    """
    hhmm = ahora.strftime("%H:%M")
    from .comisiones import dia_de_pago
    if dia_de_pago(ahora.date()) == ahora.date() and hhmm == HORA_PAGO_VENDEDORES \
            and ("vendedores", ahora.date()) not in enviados:
        enviados.add(("vendedores", ahora.date()))
        texto = await por_pagar_a_vendedores(libreta, ahora.date())
        if texto:
            await avisos.enviar("secretaria_vendedores_por_pagar", {"texto": texto})
    from . import activacion
    from .paciente_whatsapp import recordar_citas
    for f in await libreta.todas_las_fichas():
        if activacion.por_pagar(f) or await activacion.cerrar_si_termino(libreta, avisos, f, ahora):
            continue        # sin activar o desafiliado: no se le manda nada
        await recordatorios(libreta, avisos, f, ahora)
        await recordar_citas(libreta, avisos, f, ahora, enviados)      # al paciente que la sacó por WhatsApp
        await tarjeta_ordenes(libreta, avisos, f, ahora, enviados)
        await llamadas_de_coordinacion(libreta, avisos, f, ahora, enviados)
        if f.regalo_pendiente and f.regalo_pendiente.get("dia", "9") <= ahora.date().isoformat() \
                and hhmm >= f.hora_agenda:   # el beso o la rosa virtual por recomendar (no se cobra: es nuestro)
            from .referidos import texto_regalo
            amigo = f.regalo_pendiente.get("amigo", "Su amigo")
            f.regalo_pendiente = {}
            await libreta.guardar_ficha(f)
            await avisos.enviar("secretaria_regalo", {"cliente_id": f.cliente_id, "texto": texto_regalo(f, amigo)})
        from .respuestas import insistir
        await insistir(libreta, avisos, f, ahora)   # «¿cómo vamos?» / pendientes, nota de voz cada 1 h 30 en la ventana
        if hhmm == f.hora_agenda and cobro.toca_cobrar(f, ahora.date()):   # cobro por Yape con la agenda
            f.ultimo_cobro = ahora.date().isoformat()
            await libreta.guardar_ficha(f)
            c = cobro.nuevo_cobro(f, ahora)   # código interno con el monto, ligado a su celular
            await libreta.guardar_cobro(c)
            await avisos.enviar("secretaria_cobro", {**cobro.mensaje(f, vocativo(f), ahora.date()), "cobro": c.id})
        if hhmm == f.hora_agenda and cobro.toca_avisar_prueba(f, ahora.date()):   # la prueba gratis termina
            f.ultimo_cobro = ahora.date().isoformat()
            await libreta.guardar_ficha(f)
            await avisos.enviar("secretaria_fin_prueba", cobro.mensaje_fin_prueba(f, vocativo(f), ahora.date()))
        if f.aviso_del_dia:
            hasta = datetime.fromisoformat(f.aviso_hasta) if f.aviso_hasta else None
            desde = datetime.fromisoformat(f.aviso_desde) if f.aviso_desde else None
            vencio = (hasta and ahora >= hasta) or (not hasta and desde and ahora.date() > desde.date())
            if vencio:
                texto = await resumen_del_aviso(libreta, f, desde or ahora, hasta or ahora)
                f.aviso_del_dia = f.aviso_desde = f.aviso_hasta = ""
                await libreta.guardar_ficha(f)
                await avisos.enviar("secretaria_fin_aviso", {"cliente_id": f.cliente_id, "texto": texto})
        for clase, hora, armar in (("agenda", f.hora_agenda if f.activa("agenda_manana") else "", agenda_de_hoy),
                                   ("resumen", f.hora_resumen if f.activa("resumen_noche") else "", resumen_del_dia)):
            clave = (f.cliente_id, clase, ahora.date())
            if hora == hhmm and clave not in enviados:
                enviados.add(clave)
                if not await hay_algo(libreta, f, clase, ahora.date()):
                    continue   # no se manda (ni se cobra) un WhatsApp vacío
                texto = await armar(libreta, f, ahora.date())
                datos = {"cliente_id": f.cliente_id, "texto": texto, "botones": BOTONES}
                if not ventana_abierta(f, ahora) and clase == "agenda" and hhmm in HORAS_TARJETA_ORDENES and not TIMBRAZO:
                    # la pregunta va dentro de la agenda: una sola plantilla en vez de dos
                    datos["texto"] += f"\n\n¿Necesita dar órdenes a {su_secretaria(f)}? Responda «sí» o «no»."
                    datos["botones"] = ["Sí", "No"]
                if clase == "resumen" and not ventana_abierta(f, ahora):
                    datos["botones"] = ["⏱️ Mis minutos", "🎙️ Dar órdenes"]   # sus minutos, gratis si toca
                # Héctor 15-dic 8:01: todo se cobra (agenda y resumen descuentan como un recordatorio).
                await _enviar_cobrando(libreta, avisos, f, f"secretaria_{'agenda' if clase == 'agenda' else 'resumen_diario'}",
                                       datos, ahora)
                if clase == "resumen" and ventana_abierta(f, ahora):   # sus minutos aparte (gratis en la ventana)
                    llamadas = await libreta.llamadas_del_dia(f.cliente_id, ahora.date())
                    await avisos.enviar("secretaria_minutos_del_dia", {
                        "cliente_id": f.cliente_id, "texto": await cuenta_de_minutos(libreta, f, llamadas)})


async def programador(libreta, avisos):
    """Revisa cada minuto si a algún cliente le toca su agenda o su resumen."""
    enviados: set[tuple[str, str, date]] = set()
    while True:
        try:
            await revisar(libreta, avisos, datetime.now(LIMA), enviados)
        except Exception as e:
            logger.exception(f"Secretaria: falló el resumen programado: {e}")
        await asyncio.sleep(60 - datetime.now(LIMA).second)
