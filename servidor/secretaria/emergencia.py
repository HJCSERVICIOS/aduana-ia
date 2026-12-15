"""Emergencias: se AVISAN al instante, nunca se pasa la llamada (Héctor 15-dic, 16:56).

Antes la palabra "emergencia" desviaba la llamada al celular del profesional. Héctor lo cambió:
si los cobradores descubren esa brecha, todos dirán "emergencia" y el profesional contestará
creyendo que es real. Ahora:
  - Siempre está activo (no se puede apagar).
  - Se busca un PAQUETE de palabras, general y según la profesión (abogado: detención, embargo;
    ingeniero: se cae el edificio, derrumbe; médico: no respira...). Nadie tiene que decir la
    palabra "emergencia": "mi hijo tuvo un accidente" o "mi perro se cayó" también cuentan.
  - La secretaria NO pasa la llamada: le manda al profesional, al instante, un WhatsApp de alerta
    con quién llama y qué dijo. Él decide si devuelve la llamada.

Dos seguros: sin IA (las palabras sobre la transcripción) y con IA (la secretaria tiene orden de
llamar a `emergencia` cuando lo entienda aunque no use ninguna de estas palabras).
"""

from __future__ import annotations

import re
import unicodedata

# Para todos.
GENERALES = (
    "emergencia", "urgencia", "urgentisimo", "es urgente", "es grave", "se esta muriendo", "se muere",
    "no respira", "se desmayo", "infarto", "accidente", "accidentado", "esta sangrando", "convulsion",
    "lo atropellaron", "la atropellaron", "atropello", "se cayo", "se cae", "se ha caido", "herido",
    "herida grave", "lo llevaron al hospital", "la llevaron al hospital", "esta en el hospital",
    "esta en la clinica", "incendio", "se quema", "fuga de gas", "robo", "asalto", "nos asaltaron",
    "lo detuvieron", "la detuvieron", "detenido", "detenida", "detencion", "esta preso", "esta presa",
)
# Además, según la profesión (clave de profesiones.PERFILES).
POR_RUBRO = {
    "medico": ("dolor fuerte", "fiebre alta", "reaccion al medicamento", "sangrado", "no puede respirar",
               "se pone morado", "perdio el conocimiento"),
    "odontologo": ("dolor fuerte", "hinchazon", "se rompio el diente", "sangrado"),
    "psicologo": ("crisis", "hacerse dano", "quitarse la vida", "suicid"),
    "abogado": ("comisaria", "embargo", "desalojo", "allanamiento", "orden de captura", "lo estan llevando",
                "la estan llevando", "plazo vence hoy", "audiencia es hoy"),
    "contador": ("fiscalizacion", "cuenta embargada", "embargo", "vence hoy", "clausura"),
    "ingeniero": ("se cae el edificio", "se esta cayendo", "derrumbe", "se derrumbo", "rajadura", "colapso",
                  "accidente en obra", "maquina parada", "obra paralizada", "cortocircuito"),
    "arquitecto": ("se cae el edificio", "se esta cayendo", "derrumbe", "se derrumbo", "rajadura", "colapso",
                   "problema en obra", "obra paralizada"),
    "empresario": ("se cae el pedido", "clausura", "nos clausuraron", "embargo"),
}
# "No es una emergencia" no cuenta.
NEGACION = re.compile(r"\bno\s+(es\s+)?(una\s+|nada\s+de\s+)?(emergencia|urgencia|urgente|grave)\b")


def _limpio(texto: str) -> str:
    t = unicodedata.normalize("NFKD", (texto or "").lower())
    return " ".join("".join(c for c in t if not unicodedata.combining(c)).split())


def palabras(rubro: str = "") -> tuple[str, ...]:
    return GENERALES + POR_RUBRO.get(rubro or "", ())


def es_emergencia(texto: str, rubro: str = "") -> bool:
    t = _limpio(texto)
    if not t or NEGACION.search(t):
        return False
    return any(re.search(rf"\b{p}", t) for p in palabras(rubro))
