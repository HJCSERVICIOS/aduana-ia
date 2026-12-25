"""Tope de minutos de IA por plan, recargas y aviso cuando se acaban.

Idea tomada de las recepcionistas de EE. UU. (Upfirst no cobra el spam ni los
cuelgues cortos): aquí el portero de Aduana cuelga a los robots ANTES de que
la IA conteste, así que el spam nunca gasta minutos del cliente.

Héctor 15-dic: los recordatorios que manda la secretaria también gastan minutos
(se descuentan y salen en el resumen). Cuando se están acabando, la secretaria le
muestra en qué los usó y le sugiere recargar o, mejor, subir de plan (más minutos
por menos dinero).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .modelos import (AVISO_CONSUMO, PLANES, RECARGAS, SEGUNDOS_RECORDATORIO, SEGUNDOS_RECORDATORIO_VOZ,
                      Ficha, LlamadaDia)

LIMA = ZoneInfo("America/Lima")
SEGUNDOS_GRATIS = 15        # una llamada que corta antes de esto no se cobra
MAX_SEGUNDOS_LLAMADA = 240  # ninguna llamada con la secretaria pasa de 4 minutos


@dataclass
class Saldo:
    usados_s: int
    plan_s: int  # minutos del plan + recargas del mes

    @property
    def queda_s(self) -> int:
        return max(0, self.plan_s - self.usados_s)

    @property
    def agotado(self) -> bool:
        return self.queda_s <= 0

    @property
    def avisar(self) -> bool:
        return self.usados_s >= self.plan_s * AVISO_CONSUMO

    def segundos_para_llamada(self) -> int:
        """Lo que puede durar la próxima llamada sin pasarse del plan."""
        return min(MAX_SEGUNDOS_LLAMADA, self.queda_s)


def periodo(ficha: Ficha, ahora: datetime | None = None) -> tuple[str, datetime]:
    """Los minutos van por PERÍODO PAGADO (30 días desde que paga), no por mes de calendario.

    Si pagó el 23/12, sus 45 min valen del 23/12 al 21/01; los minutos de la prueba gratis van aparte.
    Devuelve (clave para guardar el uso, desde cuándo cuenta)."""
    momento = ahora or datetime.now(LIMA)
    if PLANES.get(ficha.plan, {}).get("prueba") and ficha.prueba_desde:
        desde = datetime.fromisoformat(ficha.prueba_desde)
        return "prueba-" + desde.date().isoformat(), desde
    if ficha.pagado_hasta:
        from .cobro import DIAS_PERIODO
        if ficha.primer_periodo:     # sus 7 días de prueba y su primer mes comparten los mismos minutos
            desde = datetime.fromisoformat(ficha.primer_periodo)
            fin = (desde + timedelta(days=7 + DIAS_PERIODO)).date()
            if momento.date() < fin or (momento.date() == fin and ficha.pagado_hasta <= fin.isoformat()):
                return "activada-" + desde.date().isoformat(), desde
        inicio = date.fromisoformat(ficha.pagado_hasta) - timedelta(days=DIAS_PERIODO)
        while inicio > momento.date():          # pagó por adelantado: aún corre el período anterior
            inicio -= timedelta(days=DIAS_PERIODO)
        return inicio.isoformat(), datetime.combine(inicio, time(0, 0), LIMA)
    return momento.strftime("%Y-%m"), momento.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def saldo(libreta, ficha: Ficha, ahora: datetime | None = None) -> Saldo:
    """Pasados los 7 días de prueba, la prueba queda sin minutos aunque le sobren (las llamadas van al buzón)."""
    clave, _ = periodo(ficha, ahora)
    usados = await libreta.segundos_usados(ficha.cliente_id, clave)
    from .cobro import vencido
    momento = ahora or datetime.now(LIMA)
    if ficha.prueba_vencida(momento) or vencido(ficha, momento.date()):   # sin pagar: al buzón
        return Saldo(usados, usados)
    extra = await libreta.segundos_extra(ficha.cliente_id, clave)
    return Saldo(usados, ficha.minutos_plan * 60 + extra)


def a_cobrar(duracion_s: float) -> int:
    return 0 if duracion_s < SEGUNDOS_GRATIS else int(round(duracion_s))


async def _sumar(libreta, ficha: Ficha, segundos: int) -> tuple[Saldo, bool]:
    antes = await saldo(libreta, ficha)
    await libreta.sumar_segundos(ficha.cliente_id, segundos, periodo(ficha)[0])
    despues = await saldo(libreta, ficha)
    # Avisa una vez al cruzar el 80 % y otra vez al agotarse.
    return despues, (despues.avisar and not antes.avisar) or (despues.agotado and not antes.agotado)


async def registrar(libreta, ficha: Ficha, duracion_s: float) -> tuple[Saldo, bool]:
    """Suma la llamada. Devuelve el saldo nuevo y si hay que avisarle que se le acaban."""
    return await _sumar(libreta, ficha, a_cobrar(duracion_s))


async def cobrar_recordatorio(libreta, ficha: Ficha, texto: str, ahora: datetime,
                              voz: bool = False, extra: int = 0) -> tuple[Saldo, bool]:
    """Un recordatorio o la agenda de la mañana: se descuenta y queda en el registro del día.
    extra = lo que cobra WhatsApp en minutos si va fuera de la ventana de 24 h (plantilla)."""
    seg = (SEGUNDOS_RECORDATORIO_VOZ if voz else SEGUNDOS_RECORDATORIO) + extra
    await libreta.registrar_llamada(LlamadaDia(ficha.cliente_id, ahora, "", "recordatorio",
                                               detalle=texto[:120], segundos=seg))
    return await _sumar(libreta, ficha, seg)


def segundos_de_lectura(texto: str) -> int:
    """Lo que tarda la secretaria en leerlo en voz alta (~15 letras por segundo), mínimo 5 s."""
    return max(5, round(len(texto or "") / 15))


async def cobrar_lectura(libreta, ficha: Ficha, texto: str, ahora: datetime, que: str = "lectura de sus órdenes",
                         segundos: int | None = None) -> tuple[Saldo, bool, int]:
    """Héctor 15-dic: cuando la secretaria le LEE lo que entendió de sus órdenes, se descuenta."""
    seg = segundos if segundos is not None else segundos_de_lectura(texto)
    await libreta.registrar_llamada(LlamadaDia(ficha.cliente_id, ahora, "", "recordatorio", detalle=que, segundos=seg))
    s, avisar = await _sumar(libreta, ficha, seg)
    return s, avisar, seg


async def recargar(libreta, ficha: Ficha, paquete: str) -> Saldo:
    """Suma una recarga pagada (la llama el panel de administración al confirmar el pago)."""
    if paquete not in RECARGAS:
        raise ValueError(f"Paquete desconocido: {paquete}. Hay: {', '.join(RECARGAS)}")
    await libreta.sumar_recarga(ficha.cliente_id, RECARGAS[paquete]["minutos"] * 60, periodo(ficha)[0])
    return await saldo(libreta, ficha)


def decir_tiempo(segundos: int) -> str:
    """'2 min 05 s', '45 s', '0 s'."""
    m, s = divmod(max(0, int(segundos)), 60)
    return f"{m} min {s:02d} s" if m else f"{s} s"


def soles(x: float) -> str:
    return f"S/{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


GRUPOS = (("secretaria", "llamadas atendidas por la secretaria"), ("jefe", "llamadas suyas a la secretaria"),
          ("recordatorio", "recordatorios y agendas por WhatsApp"))


async def desglose_del_mes(libreta, ficha: Ficha) -> list[str]:
    """En qué se fueron los minutos del mes: '• 23 llamadas atendidas por la secretaria: 41 min 10 s'."""
    llamadas = [x for x in await libreta.llamadas_desde(ficha.cliente_id, periodo(ficha)[1]) if x.segundos]
    lineas = []
    for accion, nombre in GRUPOS:
        grupo = [x for x in llamadas if x.accion == accion]
        if grupo:
            lineas.append(f"• {len(grupo)} {nombre}: {decir_tiempo(sum(x.segundos for x in grupo))}")
    return lineas


def plan_siguiente(ficha: Ficha) -> tuple[str, dict] | None:
    orden = sorted(PLANES.items(), key=lambda kv: kv[1]["precio"])
    actual = PLANES.get(ficha.plan, orden[0][1])
    return next(((k, p) for k, p in orden if p["precio"] > actual["precio"]), None)


async def mensaje_minutos_bajos(libreta, ficha: Ficha, s: Saldo, vocativo: str) -> str:
    """El WhatsApp de 'se le están acabando sus minutos' (Héctor 15-dic)."""
    if PLANES.get(ficha.plan, {}).get("prueba"):
        vip = PLANES["vip_59"]
        return (f"⏳ {vocativo}, {'terminó' if s.agotado else 'está por terminar'} la prueba gratis de su "
                f"secretaria personal. Para que siga contestando sus llamadas, pase a VIP: {vip['minutos']} min al mes "
                f"por {soles(vip['precio'])} → escriba «subir plan». Mientras tanto, las llamadas van a su buzón.")
    ilimitado = PLANES.get(ficha.plan, {}).get("ilimitado")
    if ilimitado:   # uso justo: no se le vende nada, se le avisa y se revisa su caso
        return (f"⚠️ {vocativo}, este mes llegó a {decir_tiempo(s.usados_s)} de su plan ilimitado (uso justo de "
                f"{s.plan_s // 60} min). Le seguimos atendiendo; un asesor lo llamará para revisar su uso.")
    cab = (f"⚠️ {vocativo}, se le acabaron sus minutos de este período." if s.agotado else
           f"⚠️ {vocativo}, se le están acabando sus minutos: le quedan {decir_tiempo(s.queda_s)} "
           f"de {s.plan_s // 60} min.")
    lineas = [cab]
    desglose = await desglose_del_mes(libreta, ficha)
    if desglose:
        lineas += ["Los utilizó de esta manera:", *desglose]
    lineas.append("Para seguir atendiendo sus llamadas puede:")
    for k, r in RECARGAS.items():
        lineas.append(f"• Recargar {r['minutos']} min por {soles(r['precio'])} → escriba «recargar {k}».")
    sig = plan_siguiente(ficha)
    if sig:
        k, p = sig
        actual = PLANES.get(ficha.plan, {"precio": 0, "minutos": 0})
        mas_min = p["minutos"] - actual["minutos"]
        mas_soles = p["precio"] - actual["precio"]
        if p.get("ilimitado"):
            lineas.append(f"• O pasar al plan ilimitado por {soles(p['precio'])} al mes → escriba «subir plan».")
        else:
            lineas.append(f"• Mejor aún, subir a su plan de {soles(p['precio'])}: {p['minutos']} min al mes "
                          f"({mas_min} min más por solo {soles(mas_soles)} más). Así tiene más minutos por menos "
                          f"dinero → escriba «subir plan».")
    if s.agotado:
        lineas.append("Mientras tanto, las llamadas van a su buzón y le mando los mensajes; no pierde ninguna.")
    return "\n".join(lineas)
