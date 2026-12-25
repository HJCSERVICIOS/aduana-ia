"""Dónde se entrelazan Aduana y la Secretaria.

El portero de Aduana (0-6 s, sin IA) decide primero. Si el dueño del número
tiene Secretaria VIP, este módulo ajusta la decisión:

  portero dice      | cliente con Secretaria                 | resultado
  ------------------+----------------------------------------+------------------
  pasar (emergencia | —                                      | pasar (igual)
   o lista blanca)  |                                        |
  cualquiera        | llama el propio profesional            | secretaria (modo jefe)
  broma aceptada    | también tiene Aduana                   | troleo (igual)
  cualquiera        | número en su lista de pase directo     | directo: a su celular, sin IA
  colgar (robot)    | —                                      | colgar: no gasta minutos
  ia/grabado (spam) | también tiene Aduana                   | troleo (igual)
                    | solo Secretaria                        | colgar
  ia (persona)      | le quedan minutos                      | secretaria
                    | sin minutos                            | buzon (grabado, sin IA)

Clientes sin ficha de Secretaria: la decisión del portero no cambia.
"""

from __future__ import annotations

import os
from datetime import datetime

from app.portero import Decision

from app.almacen import normalizar

from .activacion import por_pagar
from .minutos import Saldo
from .modelos import Ficha
from .ordenes import es_pase_directo_por_numero


def es_el_jefe(ficha: Ficha, numero: str) -> bool:
    return bool(numero and ficha.movil and normalizar(ficha.movil) == numero)


def rutear(d: Decision, ficha: Ficha | None, saldo: Saldo | None, numero: str = "",
           ahora: datetime | None = None) -> Decision:
    """ahora: para el horario de atención y las vacaciones (sin ahora no se revisa el horario)."""
    if ficha is None or not ficha.tiene("secretaria"):
        return d
    if d.accion == "pasar":
        return d
    if por_pagar(ficha):   # aún no paga, no activa o se desafilió pero no quitó el desvío: sin IA ni minutos
        if d.accion == "colgar" or (d.spam and ficha.tiene("aduana")):
            return d
        return Decision("colgar" if d.spam else "buzon", f"{d.motivo}; Secretaria VIP sin activar", spam=d.spam)
    if es_el_jefe(ficha, numero):
        return Decision("secretaria", "llama el profesional: modo jefe")
    if d.broma and ficha.tiene("aduana"):
        return d    # broma a un contacto, aceptada por el suscriptor (app/bromas.py)
    p = es_pase_directo_por_numero(ficha, numero)
    if p:
        return Decision("directo", f"pase directo: {p.get('nombre', '')}")
    if not ficha.activa("filtro") and (d.accion == "colgar" or d.spam):
        # apagó el filtro (Héctor 22:45, se pregunta en la configuración): también los atiende la secretaria
        return Decision("buzon" if saldo is not None and saldo.agotado else "secretaria",
                        f"{d.motivo}; el cliente apagó el filtro de bots y vendedores")
    if d.accion == "colgar":
        if ficha.robots == "buzon":     # eligió «mándalos al buzón» en vez de colgar (guion 16-dic)
            return Decision("buzon", f"{d.motivo}; el cliente pidió mandar los bots al buzón", spam=True)
        return d
    if d.spam:
        if ficha.tiene("aduana"):
            return d
        return Decision("colgar", f"{d.motivo}; cliente solo con Secretaria: no se trolea", spam=True)
    fuera = ficha.no_disponible(ahora) if ahora else ""
    if fuera:   # Héctor 16-dic 04:09: el buzón toma el recado y se lo agenda igual; emergencias: timbre + WhatsApp
        return Decision("buzon", "persona real; " + ("el cliente está de vacaciones" if fuera == "vacaciones"
                                                     else "fuera del horario de atención"))
    if saldo is not None and saldo.agotado:
        return Decision("buzon", "persona real pero se acabaron los minutos del plan: buzón grabado")
    return Decision("secretaria", "persona real: atiende la Secretaria VIP")


def para_dialplan(d: Decision, ficha: Ficha | None) -> str:
    """Lo que lee extensions.conf: 'secretaria/<cliente>', 'buzon/<cliente>', 'directo/<cliente>' o la palabra sola."""
    if d.accion in ("secretaria", "buzon", "directo") and ficha:
        accion = d.accion
        # Quien eligió asistente hombre va a las ranuras «secretario» (si están encendidas)
        if accion == "secretaria" and ficha.asistente == "m" and int(os.getenv("SECRETARIO_RANURAS", "0") or 0) > 0:
            accion = "secretario"
        return f"{accion}/{ficha.cliente_id}"
    return d.accion


def mensaje_buzon(ficha: Ficha, motivo: str) -> str:
    """Lo que oye quien llama fuera de horario o en vacaciones (se graba una vez por cliente, sin IA)."""
    quien = ficha.profesional or ficha.nombre or "la persona que busca"
    quien = quien[:1].upper() + quien[1:]
    por = " porque está de vacaciones" if motivo == "vacaciones" else " en este momento"
    return (f"Hola, le habla su asistente virtual. {quien} no está disponible{por}. Esta llamada se graba y sus datos se "
            "tratan según nuestra Política de Privacidad. Deje su nombre, su número y su mensaje después del tono; "
            "si desea una cita, dígame el día y la hora, y se lo haré llegar. Gracias.")
