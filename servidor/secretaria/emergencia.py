"""Emergencias: la palabra "emergencia" (y parecidas) pasa la llamada al profesional al instante.

Decisión de Héctor (15-dic): si quien llama dice que es una emergencia, la secretaria no
pregunta nada más: deriva la llamada al celular del profesional.

Dos seguros, por si uno falla:
1. Sin IA: lo que dice quien llama llega transcrito y aquí se buscan las palabras. Si aparece,
   el servidor transfiere solo, sin esperar a que la IA decida.
2. Con IA: la secretaria tiene orden de llamar a `emergencia` cuando entienda que lo es aunque
   no diga la palabra ("mi esposo se desmayó y no respira").
"""

from __future__ import annotations

import re
import unicodedata

# Frases que activan el desvío inmediato.
PALABRAS = (
    "emergencia", "urgencia", "urgentisimo", "es grave", "se esta muriendo", "se muere", "no respira",
    "se desmayo", "infarto", "accidente", "esta sangrando", "convulsion", "lo atropellaron",
    "la atropellaron", "lo detuvieron", "la detuvieron", "esta preso", "esta presa",
)
# "No es una emergencia" no cuenta.
NEGACION = re.compile(r"\bno\s+(es\s+)?(una\s+|nada\s+de\s+)?(emergencia|urgencia|urgente|grave)\b")


def _limpio(texto: str) -> str:
    t = unicodedata.normalize("NFKD", (texto or "").lower())
    return " ".join("".join(c for c in t if not unicodedata.combining(c)).split())


def es_emergencia(texto: str) -> bool:
    t = _limpio(texto)
    if not t or NEGACION.search(t):
        return False
    return any(re.search(rf"\b{p}\b", t) for p in PALABRAS)
