"""Alta del cliente: la bienvenida y cómo empieza a usar su secretaria (Héctor 15-dic, 9:00).

No hay nada que descargar. El vendedor (visitador médico) lo registra; al instante le llega a SU WhatsApp
la tarjeta de bienvenida con la cara de su secretaria y 3 pasos:
  1. Guardar el número de su secretaria (es el mismo WhatsApp por donde le escribe).
  2. Activar el desvío de llamadas: cuando él no contesta, está ocupado o sin señal, la llamada pasa a
     su secretaria. Es un código que se marca UNA vez en el teclado del celular (sirve en Android y en
     iPhone, con cualquier operador que tenga desvío): **004*NÚMERO#. Para quitarlo: ##004#.
  3. Configurarla: escribe «configurar» y la llama; ella le pregunta todo por voz (gratis).
Más adelante, la app de Android (Play Store) solo suma botones; no es obligatoria.
"""

from __future__ import annotations

from datetime import datetime

from .modelos import PLANES, Ficha


def numero_marcable(numero: str) -> str:
    """'01 640 9000' → '016409000' (lo que se marca dentro del código de desvío)."""
    return "".join(c for c in (numero or "") if c.isdigit() or c == "+")


def codigo_desvio(numero: str) -> str:
    return f"**004*{numero_marcable(numero)}#"


def pasos(numero: str) -> list[tuple[str, str]]:
    numero = numero or "(número por asignar)"
    return [
        ("Guarda mi número", f"Guárdame como «Mi Secretaria» ({numero}). Por aquí te mando todo."),
        ("Pásame tus llamadas", f"Marca {codigo_desvio(numero)} y llama. Contesto cuando no puedas. "
                                "Para quitarlo: ##004#"),
        ("Configúrame por voz", "Escríbeme «configurar» y llámame: te pregunto todo. Esa llamada es gratis."),
    ]


def trato_y_nombre(ficha: Ficha) -> str:
    from .cobro import trato_tarjeta
    return trato_tarjeta(ficha)


def mensaje(ficha: Ficha, numero: str, vocativo: str) -> dict:
    from .asistente import g
    from .legal import enlace
    numero = numero or "(número por asignar)"
    p = PLANES[ficha.plan]
    prueba = f"Tiene {p['minutos']} minutos gratis por {p['dias']} días. " if p.get("prueba") else ""
    if ficha.garantia_hasta:
        fin = datetime.fromisoformat(ficha.garantia_hasta)
        prueba = (f"Ya está activa con {p['minutos']} minutos. Tiene hasta el {fin:%d/%m a las %H:%M} para probarla: si no "
                  "le gusta, escríbame «desafiliarme» y le devolvemos su mes (la activación asistida no). ")
    texto = (f"💜 ¡{'Bienvenida' if ficha.genero == 'f' else 'Bienvenido'}, {vocativo}! Soy {g(ficha, 'su secretaria personal', 'su secretario personal')}. {prueba}"
             f"Para empezar:\n"
             f"1️⃣ Guárdeme como «{g(ficha, 'Mi Secretaria', 'Mi Secretario')}».\n"
             f"2️⃣ Marque {codigo_desvio(numero)} y llame: así, cuando usted no pueda contestar, contesto yo. "
             f"(Para quitarlo: ##004#)\n"
             f"3️⃣ Escríbame «configurar» y llámeme: le pregunto cómo quiere que trabaje. Esa llamada es gratis.\n"
             f"📞 Cada mañana, si aún no me escribió, lo llamo a las 8 (y a las 9 y 10 si hace falta) para que me escriba «hola» por WhatsApp y coordinemos su día.\n"
             f"📅 Yo manejo su agenda: sus citas o reuniones, compromisos y llamadas. Para eso necesito que me dé "
             f"órdenes constantemente; durante el día le pregunto por lo pendiente con notas de voz.\n"
             f"▶️ Vea cómo funciono: {enlace('demo')}")
    return {"cliente_id": ficha.cliente_id, "celular": ficha.movil, "texto": texto,
            "imagen": f"/secretaria/bienvenida/{ficha.cliente_id}.png"}


def tarjeta_png(ficha: Ficha, numero: str) -> bytes:
    from .tarjeta_yape import tarjeta_bienvenida
    p = PLANES[ficha.plan]
    lema = "" if p.get("prueba") else f"Plan activo: {p['minutos']} minutos"
    if ficha.garantia_hasta:
        fin = datetime.fromisoformat(ficha.garantia_hasta)
        lema += f" · Pruébela hasta el {fin:%d/%m}"
    return tarjeta_bienvenida(trato_y_nombre(ficha), ficha.genero == "f", minutos=p["minutos"],
                              dias=p.get("dias", 30), numero=numero, pasos=pasos(numero),
                              lema=lema)
