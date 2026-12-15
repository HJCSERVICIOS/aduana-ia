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

PREGUNTA = ("Una pregunta importante: ¿prefiere que su asistente sea mujer u hombre? Hay quienes prefieren oír "
            "una voz masculina, y otros una femenina.")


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
        return "Listo. Desde ahora le habla su secretario, con voz de hombre."
    return "Listo. Seré su secretaria, con voz de mujer."
