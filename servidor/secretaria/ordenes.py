"""Órdenes del jefe (el profesional), dichas por voz o escritas.

Llegan de tres lados y todas terminan aquí, en `aplicar()`:
  1. Llama a la central desde su celular y dice la clave → "modo jefe" (llamada.py).
  2. Manda una nota de voz por WhatsApp → Gemini la escucha y la convierte en órdenes (voz.py).
  3. Escribe un WhatsApp → primero las órdenes simples sin IA (whatsapp.py), si no, Gemini.

Una frase puede traer varias órdenes. Ej.: "Si me llama la señora Carmen Suárez dile que la
sentencia está para el jueves; yo la llamo el viernes" =
  recado(Carmen Suárez, "la sentencia está para el jueves; el doctor la llamará el viernes")
  + llamar(Carmen Suárez, "comunicarle lo de su sentencia", viernes)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from app.almacen import normalizar

from . import agenda, tratamiento
from .libreta import LIMA, mismo_nombre, mismo_nombre_completo, nombre_completo
from .modelos import Cita, Ficha, Recado, Tarea

TIPOS = ("recado", "pase_directo", "quitar_pase_directo", "llamar", "ir", "hacer", "cita", "aviso", "contacto",
         "trato")
PENDIENTES = ("llamar", "ir", "hacer")  # cosas que el JEFE tiene que hacer: se le recuerdan antes
VIGENCIA_RECADO = timedelta(days=30)


@dataclass
class Orden:
    tipo: str
    nombre: str = ""
    numero: str = ""
    texto: str = ""
    fecha: str = ""   # AAAA-MM-DD
    hora: str = ""    # HH:MM
    clave: str = ""
    lugar: str = ""   # para "ir": "Vivaldi de Miraflores"

    @classmethod
    def de_dict(cls, d: dict) -> "Orden":
        return cls(**{k: str(d.get(k) or "").strip() for k in cls.__dataclass_fields__})


# ---------- pase directo ----------

def numero_de_contacto(ficha: Ficha, nombre: str) -> str:
    for n, num in ficha.contactos.items():
        if mismo_nombre(n, nombre):
            return normalizar(num)
    return ""


def _vigente(p: dict) -> bool:
    """Un pase "esperado" ("me va a llamar Pepita") vale hasta su fecha; los de siempre no vencen."""
    from .libreta import LIMA
    return not p.get("hasta") or p["hasta"] >= datetime.now(LIMA).date().isoformat()


def es_pase_directo_por_numero(ficha: Ficha | None, numero: str) -> dict | None:
    if not ficha or not numero:
        return None
    return next((p for p in ficha.pase_directo if p.get("numero") and normalizar(p["numero"]) == numero
                 and _vigente(p)), None)


def es_pase_directo_por_nombre(ficha: Ficha, nombre: str) -> dict | None:
    """Para quien llama de un número desconocido y dice su nombre (menos seguro: va marcado)."""
    return next((p for p in ficha.pase_directo if mismo_nombre_completo(p.get("nombre", ""), nombre)
                 and _vigente(p)), None)


# ---------- aplicar ----------

def _misma_persona(guardado: str, dicho: str) -> bool:
    """«María Ramos (hija)» y «Juan Ramos (hijo)» son dos personas (20-dic: el 2.º borraba al 1.º).
    Con nombre completo tiene que calzar entero; con una sola palabra («Ernesto») basta esa."""
    from .libreta import mismo_nombre_completo, nombre_completo
    if nombre_completo(dicho) and nombre_completo(guardado):
        return mismo_nombre_completo(dicho, guardado) or mismo_nombre_completo(guardado, dicho)
    return mismo_nombre(guardado, dicho)


def _fecha(o: Orden, hoy: date) -> date | None:
    try:
        f = date.fromisoformat(o.fecha)
    except ValueError:
        return None
    return f if f >= hoy else None


def _hora_valida(h: str) -> str:
    try:
        return time.fromisoformat(h).strftime("%H:%M") if h else ""
    except ValueError:
        return ""


async def _pendiente(libreta, ficha: Ficha, o: Orden, numero: str, ahora: datetime) -> str:
    """'Llamar a Carmen Suárez a las 3' → aviso a las 2:50; 'almuerzo en Vivaldi a la 1' → aviso a las 12."""
    hoy = ahora.date()
    hora = _hora_valida(o.hora)
    f = _fecha(o, hoy) or (hoy if hora and not o.fecha else None)
    if not f:
        return f"⚠️ No entendí la fecha para: {o.texto}."
    t = Tarea(ficha.cliente_id, o.texto, f, o.nombre, numero, hora=hora, tipo=o.tipo, lugar=o.lugar)
    momento = t.momento()
    if momento and momento <= ahora:
        return f"⚠️ Esa hora ya pasó: {o.texto} ({agenda.decir_hora(momento)}). Dígame otra hora."
    await libreta.crear_tarea(t)
    donde = f" en {o.lugar}" if o.lugar else ""
    if not momento:
        return f"Se lo recuerdo el {agenda.decir_dia(f)} en su agenda de la mañana: {o.texto}{donde}."
    aviso = momento - timedelta(minutes=t.avisar_min)
    cuando = "hoy" if f == hoy else f"el {agenda.decir_dia(f)}"
    return (f"Anotado {cuando} {agenda.a_las(momento)}: {o.texto}{donde}. "
            f"Le aviso por WhatsApp {agenda.a_las(aviso)}"
            + (" (una hora antes)." if t.tipo == "ir" else "."))


async def aplicar(libreta, ficha: Ficha, ordenes: list[Orden], ahora: datetime | None = None,
                  avisos=None) -> list[str]:
    """Ejecuta las órdenes y devuelve una confirmación por cada una (se lee o se manda por WhatsApp)."""
    ahora = ahora or datetime.now(LIMA)
    hoy = ahora.date()
    hechas: list[str] = []
    cambio_ficha = False
    for o in ordenes:
        numero = normalizar(o.numero) or (numero_de_contacto(ficha, o.nombre) if o.nombre else "")
        if o.tipo == "recado" and o.nombre and o.texto:
            r = await libreta.crear_recado(Recado("", ficha.cliente_id, o.nombre, o.texto, numero, o.clave,
                                                  vence=ahora + VIGENCIA_RECADO))
            extra = " Le pediré la clave." if r.clave else ""
            if not nombre_completo(o.nombre):
                extra += " ⚠️ Dígame también su apellido: identifico a quien llama por nombre y apellido."
            if avisos is not None and ficha.recados_whatsapp and numero and not r.clave:
                # guion 16-dic: eligió «mándeselo por WhatsApp ahora mismo» (plantilla, 40 s)
                from .respuestas import avisar_por_whatsapp
                await avisar_por_whatsapp(libreta, avisos, ficha, {"nombre": o.nombre, "numero": numero,
                                                                   "respuesta": o.texto, "recado_id": r.id}, ahora)
                extra += " Ya se lo envié por WhatsApp; si llama, se lo repito."
            hechas.append(f"Recado para {o.nombre}: «{o.texto}».{extra}")
        elif o.tipo in PENDIENTES and o.texto:
            hechas.append(await _pendiente(libreta, ficha, o, numero, ahora))
        elif o.tipo == "cita" and o.nombre:
            f = _fecha(o, hoy)
            try:
                h = time.fromisoformat(o.hora)
            except ValueError:
                h = None
            if not f or not h:
                hechas.append(f"⚠️ Falta día u hora para la cita de {o.nombre}.")
                continue
            inicio = datetime.combine(f, h, LIMA)
            fin = inicio + timedelta(minutes=ficha.minutos_por_cita)
            from . import google_calendar
            if await libreta.citas_entre(ficha.cliente_id, inicio, fin) or await google_calendar.ocupado(ficha, inicio, fin):
                hechas.append(f"⚠️ Ya tiene algo el {agenda.decir_hora(inicio)}; no agendé a {o.nombre}.")
                continue
            # El jefe manda: puede agendar fuera del horario de atención.
            cita = await libreta.guardar_cita(Cita(ficha.cliente_id, inicio, fin, o.nombre, numero, o.texto))
            await google_calendar.poner_cita(ficha, cita, por_confirmar=False)
            hechas.append(f"Cita con {o.nombre} el {agenda.decir_hora(inicio)}.")
        elif o.tipo == "esperar" and o.nombre:
            # "que me llame mañana a las 3" / "me va a llamar Pepita": cuando llame, se la paso (solo ese día).
            f = _fecha(o, hoy) or hoy
            ficha.pase_directo = [p for p in ficha.pase_directo
                                  if not (p.get("hasta") and mismo_nombre(p.get("nombre", ""), o.nombre))]
            ficha.pase_directo.append({"nombre": o.nombre, "numero": numero, "hasta": f.isoformat()})
            cambio_ficha = True
            cuando = "hoy" if f == hoy else f"el {agenda.decir_dia(f)}"
            hora = _hora_valida(o.hora)
            hechas.append(f"Cuando llame {o.nombre} {cuando}" + (
                f" (la espera {agenda.a_las(datetime.combine(f, time.fromisoformat(hora)))})" if hora else "")
                + ", le paso la llamada.")
        elif o.tipo == "pase_directo" and o.nombre:
            ficha.pase_directo = [p for p in ficha.pase_directo if not _misma_persona(p.get("nombre", ""), o.nombre)]
            ficha.pase_directo.append({"nombre": o.nombre, "numero": numero})
            cambio_ficha = True
            hechas.append(f"Cuando llame {o.nombre}, le paso la llamada directo" +
                          ("." if numero else ". Mándame su contacto para reconocer su número."))
        elif o.tipo == "quitar_pase_directo" and o.nombre:
            ficha.pase_directo = [p for p in ficha.pase_directo if not _misma_persona(p.get("nombre", ""), o.nombre)]
            cambio_ficha = True
            hechas.append(f"{o.nombre} ya no pasa directo: lo atiendo yo.")
        elif o.tipo == "contacto" and o.nombre and numero:
            ficha.contactos[o.nombre] = numero
            for p in ficha.pase_directo:  # completa el pase directo que esperaba este número
                if mismo_nombre(p.get("nombre", ""), o.nombre) and not p.get("numero"):
                    p["numero"] = numero
            cambio_ficha = True
            hechas.append(f"Guardé a {o.nombre}: {numero}.")
        elif o.tipo == "trato" and (o.texto or o.nombre):
            primer = (ficha.nombre.split() or [""])[0].lower()
            if o.texto and (o.texto.lower().strip(" .") in (primer, "mi nombre", "por mi nombre", "su nombre")):
                o.texto = "nombre"     # «llámame por mi nombre»: Gemini a veces devuelve el nombre mismo
            try:
                nuevo = tratamiento.aplicar(ficha, tratamiento=o.texto or None, nombre=o.nombre or None)
            except ValueError as e:
                hechas.append(f"⚠️ No entendí cómo llamarte. {e}.")
                continue
            cambio_ficha = True
            hechas.append(f"Desde ahora contesto así: «{nuevo}»")
        elif o.tipo == "aviso":
            ficha.aviso_del_dia = o.texto
            ficha.aviso_desde = ahora.isoformat() if o.texto else ""
            hasta = ""
            if o.texto and o.hora:
                try:
                    f = _fecha(o, hoy) or hoy
                    fin = datetime.combine(f, time.fromisoformat(o.hora), LIMA)
                    hasta = fin.isoformat() if fin > ahora else ""
                except ValueError:
                    pass
            ficha.aviso_hasta = hasta
            cambio_ficha = True
            if not o.texto:
                hechas.append("Aviso borrado.")
            else:
                vence = (f" Vale hasta el {agenda.decir_hora(datetime.fromisoformat(hasta))}; a esa hora le mando "
                         "quién llamó mientras tanto.") if hasta else " Vale hasta el fin del día."
                hechas.append(f"Les diré a todos: «{o.texto}».{vence}")
        else:
            hechas.append(f"⚠️ No pude hacer: {o.tipo} {o.nombre} {o.texto}".strip())
    if cambio_ficha:
        await libreta.guardar_ficha(ficha)
    return hechas
