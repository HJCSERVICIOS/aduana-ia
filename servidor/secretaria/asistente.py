"""¿Mujer u hombre? (Héctor 15-dic 23:41).

En la configuración se pregunta si el cliente quiere que su asistente sea mujer u hombre: hay quien prefiere
una voz masculina (por ejemplo, el ingeniero cuya esposa no quiere oír una voz de mujer) o al revés. Cambia
la VOZ (Gemini Live en las llamadas, Piper en las notas de voz, el navegador en el simulador) y los TEXTOS
en concordancia: "soy su secretario", "el asistente virtual", "mis amigos secretarios virtuales"…
Por defecto, mujer (la marca es Secretaria VIP).
"""
from __future__ import annotations

import os
import re
import unicodedata

from .modelos import Ficha

# Voces de Gemini Live (cambiables por variable de entorno). Aoede: femenina cálida; Charon: masculina serena.
VOZ_GEMINI_MUJER = os.getenv("SECRETARIA_VOZ_GEMINI", "Aoede")
VOZ_GEMINI_HOMBRE = os.getenv("SECRETARIA_VOZ_GEMINI_HOMBRE", "Charon")
VOZ_PIPER_MUJER = os.getenv("SECRETARIA_VOZ_PIPER", "/srv/voces/es_MX-claude-high.onnx")
VOZ_PIPER_HOMBRE = os.getenv("SECRETARIA_VOZ_PIPER_HOMBRE", "/srv/voces/es_MX-ald-medium.onnx")

# Guion aprobado (Héctor 16-dic 01:30): solo esto, nada más.
PREGUNTA = "¿Prefiere que su asistente tenga voz masculina o voz femenina?"


def es_hombre(f: Ficha) -> bool:
    return getattr(f, "asistente", "f") == "m"


def g(f: Ficha, mujer: str, hombre: str) -> str:
    """Elige la palabra según el asistente: g(f, "sola", "solo")."""
    return hombre if es_hombre(f) else mujer


def secretaria(f: Ficha) -> str:
    return g(f, "secretaria", "secretario")


def su_secretaria(f: Ficha) -> str:
    return g(f, "su secretaria", "su secretario")


def la_asistente(f: Ficha) -> str:
    return g(f, "la asistente virtual", "el asistente virtual")


def amigas(f: Ficha) -> str:
    return g(f, "mis amigas secretarias virtuales", "mis amigos secretarios virtuales")


def voz_gemini(f: Ficha) -> str:
    return g(f, VOZ_GEMINI_MUJER, VOZ_GEMINI_HOMBRE)


def voz_piper(f: Ficha) -> str:
    v = g(f, VOZ_PIPER_MUJER, VOZ_PIPER_HOMBRE)
    return v if os.path.exists(v) or not es_hombre(f) else VOZ_PIPER_MUJER


def _llano(t: str) -> str:
    t = unicodedata.normalize("NFD", (t or "").lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def leer(texto: str) -> str | None:
    """'hombre', 'varón', 'que sea él', 'un secretario' → 'm'; 'mujer', 'femenina', 'secretaria' → 'f'."""
    t = _llano(texto)
    m = bool(re.search(r"\b(hombre|varon|masculin[oa]|caballero|secretario|asistente hombre|el|chico|senor)\b", t))
    f = bool(re.search(r"\b(mujer|femenin[oa]|dama|secretaria|ella|chica|senora|senorita)\b", t))
    if m and not f:
        return "m"
    if f and not m:
        return "f"
    return None


def elegir(f: Ficha, quien: str) -> str:
    """Guarda la elección y devuelve lo que dice el asistente (ya con su voz nueva)."""
    f.asistente = "m" if quien == "m" else "f"
    if f.asistente == "m":
        return "Listo. Desde ahora le habla su secretario."
    return "Listo."


# ── Nombre de la secretaria y activación por voz (Héctor 18-dic 23:53 y 19-dic) ─────────────────────────────
# Tras elegir mujer u hombre, el cliente le pone NOMBRE («Laura») y ella lo usa al presentarse. En la app la
# palabra clave es solo «secretaria» / «secretario» al inicio de la frase; el nombre es opcional (Héctor 19-dic).
# La app escucha con Vosk (lista cerrada) y pasa la orden a texto con Whisper, todo DENTRO del celular.
PREGUNTA_NOMBRE = "¿Qué nombre le quiere poner a su {secretaria}? Por ejemplo: {ejemplos}."
EJEMPLOS_MUJER = "Laura, Carmen o Sofía"
EJEMPLOS_HOMBRE = "Carlos, Martín o Andrés"

# Palabras que no son un nombre: «ponle», «que se llame», «mi secretaria», «se llamará»...
_RELLENO = {"ponle", "ponerle", "pon", "que", "se", "llame", "llamara", "llama", "de", "nombre", "el", "la",
            "mi", "su", "secretaria", "secretario", "asistente", "quiero", "quisiera", "como", "a", "le", "lo",
            "dile", "llamala", "llamalo", "seria", "sera", "este", "esta", "ella", "el", "pues", "bueno", "ya",
            "me", "gusta", "ponerle", "llamarla", "llamarlo", "si", "no", "y", "gustaria", "elijo", "prefiero", "por", "favor", "un", "una", "va", "ser", "llamarse"}


def pregunta_nombre(f: Ficha) -> str:
    return PREGUNTA_NOMBRE.format(secretaria=secretaria(f), ejemplos=g(f, EJEMPLOS_MUJER, EJEMPLOS_HOMBRE))


def leer_nombre(texto: str) -> str | None:
    """«Que se llame Laura» → «Laura»; «ponle María José» → «María José». Hasta 2 palabras, solo letras."""
    if re.search(r"\b(no se|no lo se|no tengo idea|despues|todavia|cualquiera|usted elija)\b", _llano(texto)):
        return None
    palabras = re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+", texto or "")
    utiles = [p for p in palabras if _llano(p) not in _RELLENO]
    if not utiles or len(utiles) > 2 or any(len(p) < 2 for p in utiles):
        return None
    return " ".join(p[:1].upper() + p[1:].lower() for p in utiles)


def nombre(f: Ficha) -> str:
    return getattr(f, "nombre_asistente", "") or ""


def poner_nombre(f: Ficha, n: str) -> str:
    """Guarda el nombre y devuelve lo que dice ella. La app de su celular toma el nombre nuevo sola."""
    f.nombre_asistente = n
    return (f"{g(f, 'Encantada', 'Encantado')}: desde ahora me llamo {n}. En la app de su celular basta con "
            f"decir «{secretaria(f).capitalize()}» y su orden.")


def activacion(f: Ficha) -> dict:
    """Lo que la app necesita para despertar: la palabra (secretaria/secretario) y el nombre."""
    return {"palabra": secretaria(f), "nombre": nombre(f),
            "frase": f"{secretaria(f)} {nombre(f)}".strip()}
