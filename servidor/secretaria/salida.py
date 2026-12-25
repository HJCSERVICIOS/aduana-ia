"""A quién le llega cada aviso de la Secretaria y con qué texto (Héctor 25-dic: «el cliente necesita recibir
el resumen y la alerta por WhatsApp»).

Es la MISMA regla para el simulador (que pone cada aviso en el chat de un celular de mentira) y para el
WhatsApp real (`whatsapp_meta.py`, que lo manda por la API de Meta). Así lo que se prueba en el simulador es
lo que sale de verdad.

Cada aviso se vuelve una lista de `Envio`. El campo `rol` dice adónde va:
  jefe     → el WhatsApp del profesional (ficha.movil)
  tercero  → el WhatsApp de quien llamó (siempre con plantilla: nunca nos escribió)
  vendedor → el celular del vendedor
  admin    → el WhatsApp de la empresa (Héctor): revisiones a mano, comisiones por pagar
  central  → no es un WhatsApp: la central tiene que MARCAR (timbrazo, «llámala y dile»)
  interno  → solo queda registrado (p. ej. el resumen de cada llamada cuando el cliente pidió «resumen de la noche»)
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from . import minutos
from .modelos import Ficha

ROLES_WHATSAPP = ("jefe", "tercero", "vendedor", "admin")


@dataclass
class Envio:
    rol: str
    para: str = ""            # celular (el que haya en la ficha o en el aviso)
    texto: str = ""
    imagen: str = ""          # ruta de la API (/secretaria/...png): se baja con el token
    botones: list = field(default_factory=list)
    voz: str = ""             # texto que va también como nota de voz, o ruta de un .ogg ya hecho
    plantilla: bool = False   # True = la persona no nos escribió en 24 h: Meta exige plantilla aprobada
    evento: str = ""
    datos: dict = field(default_factory=dict)


def _dur(s) -> str:
    return minutos.decir_tiempo(int(s)) if s else "0 s"


def _fecha_hora(iso: str) -> str:
    from datetime import datetime
    try:
        d = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return iso or ""
    return d.strftime("%d/%m a las %H:%M")


def texto_resumen_llamada(datos: dict) -> str:
    partes = [f"recado entregado: {x}" for x in datos.get("recados_entregados", [])]
    partes += [f"mensaje: {m.get('mensaje')}" for m in datos.get("mensajes", [])]
    partes += [f"cita: {c}" for c in datos.get("citas", [])]
    if datos.get("transferida"):
        partes.append("te pasé la llamada")
    quedan = datos.get("minutos_quedan")
    return (f"📞 Llamó {datos.get('nombre') or datos.get('numero')} ({_dur(datos.get('duracion_s', 0))}). "
            + ("; ".join(partes) or "No dejó mensaje.")
            + (f" Le quedan {quedan} min." if quedan is not None else ""))


def armar(evento: str, datos: dict, ficha: Ficha | None) -> list[Envio]:
    """Convierte un aviso `secretaria_*` en lo que hay que mandar. No manda nada."""
    cel = datos.get("celular") or (ficha.movil if ficha else "")
    texto = datos.get("texto", "")
    comun = dict(evento=evento, datos=datos, imagen=datos.get("imagen", ""), botones=list(datos.get("botones") or []),
                 voz=datos.get("voz", ""), plantilla=bool(datos.get("plantilla")))
    jefe_movil = ficha.movil if ficha else ""

    if evento == "secretaria_resumen":   # lo que pasó en una llamada
        texto = texto_resumen_llamada(datos)
        if ficha and ficha.modo_aviso != "inmediato":   # va a su resumen de la noche, no al instante
            return [Envio("interno", "", texto, evento=evento, datos=datos)]
        return [Envio("jefe", jefe_movil, texto, evento=evento, datos=datos)]
    if evento in ("secretaria_mensaje", "secretaria_urgente"):
        texto = texto or (f"{'🚨 URGENTE ' if evento.endswith('urgente') else ''}📩 {datos.get('nombre')}: "
                          f"{datos.get('mensaje')}")
        audio = datos.get("audio") or ""
        return [Envio("jefe", jefe_movil or cel, texto, **{**comun, "voz": audio or comun["voz"]})]
    if evento == "secretaria_emergencia":
        sale = []
        if datos.get("timbrar"):   # Héctor 16-dic: primero suena su celular, luego el WhatsApp
            sale.append(Envio("central", jefe_movil or cel, "📳 (suena su celular: timbre de emergencia)",
                              evento="secretaria_timbrazo", datos={**datos, "n": 0, "emergencia": True}))
        texto = texto or (f"🚨 EMERGENCIA. Llama: {datos.get('nombre') or 'alguien'}"
                          + (f", número {datos.get('numero')}" if datos.get('numero') else "")
                          + f". Dice: «{datos.get('motivo', '')}». No le pasé la llamada: si desea, la devuelve; "
                            "si no, queda registrada en su archivo.")
        return sale + [Envio("jefe", jefe_movil or cel, texto, **comun)]
    if evento == "secretaria_timbrazo":
        texto = (f"📞 Llamada de «Mi Secretaria» ({datos.get('n', 1)}.ª llamada de coordinación). "
                 f"Si contesta, escucha: «{datos.get('si_contesta', '')}»")
        return [Envio("central", jefe_movil or cel, texto, evento=evento, datos=datos)]
    if evento == "secretaria_aviso_whatsapp":   # sale del WhatsApp de la empresa hacia quien llamó
        return [Envio("tercero", datos.get("numero", ""), datos.get("texto", ""), evento=evento, datos=datos,
                      plantilla=True)]
    if evento == "secretaria_devolver_llamada":   # la central la llama de parte del profesional
        texto = (f"📞 La central llama a {datos.get('nombre')} ({datos.get('numero')}) y le dice: "
                 f"«{datos.get('dice')}»")
        return [Envio("central", datos.get("numero", ""), texto, evento=evento, datos=datos)]
    if evento == "secretaria_directo":
        texto = texto or f"📲 Pase directo: {datos.get('nombre') or datos.get('quien') or datos.get('numero')} te está llamando."
        return [Envio("jefe", jefe_movil, texto, **comun)]
    if evento == "secretaria_cita":   # «celular» aquí es el de quien pidió la cita: el aviso va al jefe
        texto = texto or (f"📅 Cita agendada: {datos.get('nombre') or datos.get('celular')} el "
                          f"{_fecha_hora(datos.get('inicio', ''))}"
                          + (f" ({datos.get('motivo')})" if datos.get("motivo") else "") + ".")
        return [Envio("jefe", jefe_movil, texto, **comun)]
    if evento == "secretaria_yape_por_revisar":
        texto = (f"⚠️ Revisar a mano: captura de {datos.get('doctor')} por {minutos.soles(float(datos.get('monto') or 0))} "
                 f"y Yape de «{datos.get('nombre_yape')}» no calzan solos.")
        return [Envio("admin", "", texto, evento=evento, datos=datos)]
    if evento == "secretaria_configurar_pedida":
        return [Envio("interno", "", "El cliente pidió configurar su secretaria por voz (su próxima llamada entra "
                                     "en ese modo).", evento=evento, datos=datos)]
    if evento in ("secretaria_comision", "secretaria_comision_pagada"):
        sale = [Envio("vendedor", datos.get("celular", ""), texto, **comun)] if datos.get("celular") else []
        if evento == "secretaria_comision" or not sale:   # copia para la empresa: sabe qué le debe a quién
            sale.append(Envio("admin", "", "(copia) " + texto, evento=evento, datos=datos))
        return sale
    if not texto:
        texto = f"[{evento}] " + ", ".join(f"{k}={v}" for k, v in datos.items() if k != "cliente_id")
    if not cel:   # sin cliente ni celular (p. ej. vendedores por pagar): a la empresa
        return [Envio("admin", "", texto, **comun)]
    return [Envio("jefe", cel, texto, **comun)]


def numero_admin() -> str:
    return os.getenv("SECRETARIA_ADMIN_WHATSAPP", "")
