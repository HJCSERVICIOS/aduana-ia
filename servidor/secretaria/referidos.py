"""Recomendaciones (Héctor 15-dic 23:37).

Cada cliente tiene un enlace para compartir con amigos y familia: abre el WhatsApp de la empresa con un
mensaje ya escrito que trae su código. El amigo se registra solo, desde su celular, sin vendedor (no hay
comisión de vendedor). Sin premio en minutos (Héctor 23:39: «tiene los medios»): el regalo es emotivo y va solo por TEXTO a su
WhatsApp. Primero es una PROMESA («si me recomienda, mañana le envío su súper beso virtual»; a ella, su
súper rosa virtual) y se cumple al día siguiente de que un recomendado se registre (Héctor 23:45).
Y si en su agenda hay una reunión con amigos o familia, esa mañana la secretaria le sugiere, con gracia,
que la recomiende.
"""
from __future__ import annotations

import hashlib
import re
from urllib.parse import quote

from .asistente import amigas, es_hombre
from .modelos import Ficha



def codigo(f: Ficha) -> str:
    return "R" + hashlib.sha1(f.cliente_id.encode()).hexdigest()[:5].upper()


def leer_codigo(texto: str) -> str:
    m = re.search(r"\b(R[0-9A-F]{5})\b", (texto or "").upper())
    return m.group(1) if m else ""


def _wa(whatsapp_empresa: str, texto: str) -> str:
    n = "".join(c for c in whatsapp_empresa if c.isdigit())
    if len(n) == 9:
        n = "51" + n
    return f"https://wa.me/{n}?text={quote(texto)}" if n else ""


def enlace(f: Ficha, whatsapp_empresa: str) -> str:
    return _wa(whatsapp_empresa, f"Hola, quiero mi Secretaria VIP. Me recomendó {f.nombre or f.negocio} ({codigo(f)}).")


def enlace_corto(f: Ficha, url_publica: str) -> str:
    """Héctor 23:42: el enlace va «oculto»: corto, y WhatsApp lo muestra con la imagen «Recomiéndame» encima
    (vista previa). Hoy lleva al WhatsApp de la empresa; cuando exista la app, a su descarga."""
    return f"{url_publica.rstrip('/')}/secretaria/r/{codigo(f)}" if url_publica else ""


def destino(cod: str, quien: str, whatsapp_empresa: str, url_descarga: str = "") -> str:
    """Adónde lleva el enlace corto: la descarga de la app (Play Store guarda el código en «referrer») o, mientras
    no haya app, el WhatsApp de la empresa con el mensaje ya escrito."""
    if url_descarga:
        return f"{url_descarga}{'&' if '?' in url_descarga else '?'}referrer={quote('ref=' + cod)}"
    de = f"Me recomendó {quien} ({cod})." if quien else f"Código de recomendación: {cod}."
    return _wa(whatsapp_empresa, f"Hola, quiero mi Secretaria VIP. {de}")


def pagina_corta(destino_url: str, imagen_url: str) -> str:
    """Lo que ve WhatsApp al armar la vista previa (la imagen neutra) y lo que abre la persona (redirige)."""
    from html import escape
    d, i = escape(destino_url, quote=True), escape(imagen_url, quote=True)
    return f"""<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Recomiéndame</title>
<meta property="og:title" content="Recomiéndame">
<meta property="og:description" content="Contesta tus llamadas cuando tú no puedes, toma recados y te recuerda todo.">
<meta property="og:image" content="{i}"><meta property="og:image:width" content="800"><meta property="og:image:height" content="800">
<meta http-equiv="refresh" content="0;url={d}">
</head><body style="font-family:sans-serif;text-align:center;padding:40px">
<a href="{d}">Toque aquí para continuar</a></body></html>"""


def mensaje_para_compartir(f: Ficha, whatsapp_empresa: str, url_publica: str = "") -> str:
    """Lo que el cliente reenvía a sus amigos. Neutro: «mi asistente virtual», sin hombre ni mujer (Héctor 23:43)."""
    url = enlace_corto(f, url_publica) or enlace(f, whatsapp_empresa)
    como = f"👉 {url}" if url else f"Escríbele al WhatsApp de Secretaria VIP con el código {codigo(f)}."
    return ("Te recomiendo a mi asistente virtual: contesta mis llamadas cuando no puedo, me da los recados, me "
            f"agenda y me recuerda todo. Se paga el mes y, si en 7 días no convence, devuelven ese mes (la activación asistida no). {como}")


def regalo(f: Ficha) -> str:
    """A ella una rosa; a él un beso (de su secretaria) o un abrazo (si eligió secretario)."""
    if f.genero == "f":
        return "su súper rosa virtual 🌹"
    return "su súper abrazo virtual 🤗" if es_hombre(f) else "su súper beso virtual 😘"


def promesa(f: Ficha) -> str:
    from .aviso_voz import vocativo
    return (f"{vocativo(f)}, si me recomienda a {amigas(f)}, mañana le envío "
            f"{regalo(f)}.")


def respuesta_compartir(f: Ficha, trato: str, whatsapp_empresa: str, url_publica: str = "") -> str:
    return (f"😊 Con gusto, {trato}. Reenvíe el mensaje de abajo a sus amigos y familia (sale con la imagen "
            f"«Recomiéndame»). Si me recomienda, mañana le envío {regalo(f)}.")


def texto_regalo(f: Ficha, amigo: str) -> str:
    from .aviso_voz import vocativo
    r = regalo(f)
    emoji, cosa = r.split()[-1], " ".join(r.split()[1:-1])      # "rosa virtual", "beso virtual"…
    return (f"{emoji} {vocativo(f)}, aquí está su {cosa}, por recomendarme a {amigas(f)}. "
            f"{amigo} ya tiene su asistente. ¡Gracias!")


_SOCIAL = re.compile(r"(?i)\b(pichanga|fulbito|partido|fiesta|cumplea[ñn]os|cumple|parrilla|almuerzo|cena|"
                     r"reuni[oó]n (con|de) (amigos|la promo|exalumnos|familia)|promo|matrimonio|boda|baby shower|"
                     r"juerga|chelas|bautizo)\b")


def es_social(texto: str) -> bool:
    return bool(_SOCIAL.search(texto or ""))


def sugerencia_social(f: Ficha, evento: str) -> str:
    """Héctor: «aprovechando que ya estás en una reunión… le va a causar gracia y nos va a recomendar»."""
    from .aviso_voz import vocativo
    return (f"😉 {vocativo(f)}, hoy tiene «{evento}». Si a sus amigos les gusta cómo le contesto, recomiéndeme a mí y a "
            f"{amigas(f)}. Si me recomienda, mañana le envío {regalo(f)}. Escriba «recomendar» y le paso el "
            "mensaje para reenviar.")
