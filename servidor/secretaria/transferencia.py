"""Pasar la llamada a una persona en vivo, CON AVISO (Héctor 19-dic: «transferir llamada en vivo»).

Antes, la secretaria pasaba la llamada «a ciegas»: al profesional le sonaba el celular con el número de la
central y no sabía quién era; si no contestaba, o contestaba su buzón de voz, quien llamó se quedaba ahí.

Ahora (como Smith.ai o Ruby en EE. UU., «warm transfer»):
  1. La secretaria dice «Un momento, le comunico» y anota quién es y para qué llama.
  2. Al mismo tiempo le llega un WhatsApp: «📞 Le paso a Juan Pérez: quiere confirmar su cita…».
  3. Asterisk lo llama. Cuando contesta, ANTES de unirlos, escucha: «Hola, le habla su secretaria. Tengo una
     llamada para usted. Marque 1 para hablar, o 2 y le tomo el mensaje.» (si el servidor tiene Piper,
     además oye el nombre y el motivo).
  4. Marca 1 → se unen. Marca 2, no marca nada, no contesta o contesta su buzón de voz → quien llamó
     VUELVE con la secretaria, que le toma el mensaje (nunca se pierde la llamada).

Cada llamada que se intenta pasar queda aquí unos minutos, en memoria: Asterisk pregunta por ella con el
id de la llamada (nunca con un número de teléfono: la secretaria no puede marcar a cualquier número).
"""
from __future__ import annotations

import asyncio
import os
import re
import shutil
import time

from loguru import logger

from .modelos import Ficha

VIGENCIA_S = 180                    # lo que dura un intento de pasar la llamada
CARPETA_ANUNCIOS = os.getenv("SECRETARIA_ANUNCIOS_DIR", "/srv/anuncios")   # Asterisk: sounds/anuncios
PENDIENTES: dict[str, dict] = {}    # id de llamada → {cliente_id, nombre, motivo, numero, creado, estado}
ID_VALIDO = re.compile(r"^[0-9a-f]{6,32}$")


def _limpiar_viejos(ahora: float):
    for k in [k for k, v in PENDIENTES.items() if ahora - v["creado"] > VIGENCIA_S]:
        datos = PENDIENTES.pop(k)
        if datos.get("anuncio"):
            try:
                os.remove(datos["anuncio"])
            except OSError:
                pass


def registrar(llamada_id: str, cliente_id: str, nombre: str, motivo: str, numero: str) -> dict:
    ahora = time.time()
    _limpiar_viejos(ahora)
    PENDIENTES[llamada_id] = {"cliente_id": cliente_id, "nombre": nombre, "motivo": motivo, "numero": numero,
                              "creado": ahora, "estado": "llamando", "anuncio": ""}
    return PENDIENTES[llamada_id]


def buscar(llamada_id: str) -> dict | None:
    if not ID_VALIDO.match(llamada_id or ""):
        return None
    _limpiar_viejos(time.time())
    return PENDIENTES.get(llamada_id)


def marcar(llamada_id: str, estado: str) -> dict | None:
    """aceptada | rechazada | NOANSWER | BUSY | CHANUNAVAIL | CONGESTION | CANCEL | ANSWER."""
    p = buscar(llamada_id)
    if p and p["estado"] in ("llamando",):
        p["estado"] = {"ANSWER": "aceptada"}.get(estado, estado.lower()[:20])
    return p


def frase_anuncio(f: Ficha, p: dict) -> str:
    """Lo que oye el profesional al contestar (solo si el servidor tiene Piper; si no, va el audio fijo)."""
    quien = p.get("nombre") or "una persona que no dio su nombre"
    motivo = f", {p['motivo']}" if p.get("motivo") else ""
    return f"Es {quien}{motivo}."


def texto_whatsapp(f: Ficha, p: dict) -> str:
    from .aviso_voz import numero_hablado, vocativo
    quien = p.get("nombre") or "una persona que no dio su nombre"
    motivo = f": {p['motivo']}" if p.get("motivo") else ""
    num = f" ({numero_hablado(p['numero'])})" if p.get("numero") else ""
    return (f"📞 {vocativo(f)}, le paso una llamada de {quien}{num}{motivo}. Le estoy llamando desde la central: "
            "conteste y marque 1 para hablar, o 2 y le tomo el mensaje.")


async def grabar_anuncio(llamada_id: str, texto: str, voz: str = "") -> str:
    """WAV de 8 kHz para Asterisk con el nombre y el motivo. '' si no hay Piper (va solo el audio fijo)."""
    from .aviso_voz import VOZ_PIPER
    voz = voz if voz and os.path.exists(voz) else VOZ_PIPER
    if not (ID_VALIDO.match(llamada_id) and shutil.which("piper") and shutil.which("ffmpeg") and os.path.exists(voz)):
        return ""
    os.makedirs(CARPETA_ANUNCIOS, exist_ok=True)
    crudo = os.path.join(CARPETA_ANUNCIOS, f"{llamada_id}-crudo.wav")
    final = os.path.join(CARPETA_ANUNCIOS, f"{llamada_id}.wav")
    try:
        p = await asyncio.create_subprocess_exec("piper", "--model", voz, "--output_file", crudo,
                                                 stdin=asyncio.subprocess.PIPE)
        await asyncio.wait_for(p.communicate(texto.encode()), timeout=8)
        f = await asyncio.create_subprocess_exec("ffmpeg", "-y", "-loglevel", "error", "-i", crudo,
                                                 "-ac", "1", "-ar", "8000", "-sample_fmt", "s16", final)
        await asyncio.wait_for(f.wait(), timeout=8)
        os.chmod(final, 0o644)    # Asterisk lo lee con su propio usuario
        return final if os.path.exists(final) else ""
    except (OSError, asyncio.TimeoutError) as e:
        logger.warning(f"Secretaria: no se pudo grabar el anuncio de la transferencia: {e}")
        return ""
    finally:
        if os.path.exists(crudo):
            os.remove(crudo)


# ---------------- cuándo se pasa (lo elige el profesional por WhatsApp) ----------------

POLITICAS = {
    "nadie": "no le paso ninguna llamada: tomo el mensaje",
    "contactos": "solo le paso a sus contactos de pase directo",
    "urgentes": "solo le paso a sus contactos de pase directo; lo urgente se lo aviso por WhatsApp",
    "consultar": "si alguien pide hablar con usted, le llamo y usted decide en vivo (1 = hablar, 2 = mensaje)",
}

_CONSULTAR = re.compile(r"^(p[aá]same|pasa(me)?|comun[ií]came) (las|todas las) llamadas\b|"
                        r"^(cons[uú]ltame|preg[uú]ntame) antes de pasar", re.I)
_NADIE = re.compile(r"^no me pases (ninguna llamada|llamadas|nada)|^no pases llamadas", re.I)
_SOLO_CONTACTOS = re.compile(r"^(solo|s[oó]lo) (pasa|p[aá]same) (a )?(mis contactos|mi familia|los de pase directo)", re.I)


def responder(f: Ficha, texto: str) -> str:
    """«pásame las llamadas» / «no me pases llamadas» / «solo pásame a mi familia». '' si no es esto."""
    t = texto.strip()
    nueva = ("consultar" if _CONSULTAR.match(t) else "nadie" if _NADIE.match(t)
             else "urgentes" if _SOLO_CONTACTOS.match(t) else "")
    if not nueva:
        return ""
    f.transferir = nueva
    extra = "" if f.movil else " ⚠️ Aún no tengo su celular: dígamelo para poder pasárselas."
    return f"✅ Entendido: {POLITICAS[nueva]}.{extra}"
