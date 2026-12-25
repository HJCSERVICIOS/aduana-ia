"""Cómo quiere el cliente que la secretaria lo nombre (Héctor 15-dic).

En el registro el cliente elige su profesión (o ninguna) y cómo quiere que lo llamen:
señor, señora, señorita, su título profesional (doctora, ingeniero...) o solo su nombre.
La secretaria lo usa en el saludo:

  "Buenos días, soy la asistente virtual de la señorita María Suárez."
  "Buenos días, soy la asistente virtual del señor Carlos Concha."
  "Buenos días, soy la asistente virtual de María Suárez."

Lo cambia y lo ESCUCHA desde su celular (WhatsApp o llamando a su secretaria), no desde una web.
"""

from __future__ import annotations

import unicodedata

from .modelos import Ficha
from .profesiones import PERFILES, perfil

BASICOS = {"senor": ("señor", "m"), "senora": ("señora", "f"), "senorita": ("señorita", "f")}
SOLO_NOMBRE = "nombre"


def _llano(t: str) -> str:
    t = unicodedata.normalize("NFKD", (t or "").strip().lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def opciones(ficha: Ficha) -> list[str]:
    """Lo que puede elegir: señor, señora, señorita, solo el nombre y los títulos de su profesión."""
    p = perfil(ficha.rubro)
    titulos = [] if p.clave in ("otro", "empresario") else [p.titulo_m, p.titulo_f]
    return ["señor", "señora", "señorita", *dict.fromkeys(titulos), "solo mi nombre"]


def leer_tratamiento(texto: str) -> tuple[str, str] | None:
    """'señorita' → ('señorita', 'f'); 'ingeniera' → ('ingeniera', 'f'); 'solo mi nombre' → ('nombre', '')."""
    t = _llano(texto).removeprefix("la ").removeprefix("el ").strip()
    if t in BASICOS:
        return BASICOS[t]
    if "nombre" in t:
        return SOLO_NOMBRE, ""
    for p in PERFILES.values():
        if t == _llano(p.titulo_f) and p.titulo_f not in ("señora",):
            return p.titulo_f, "f"
        if t == _llano(p.titulo_m) and p.titulo_m not in ("señor",):
            return p.titulo_m, "m"
    return None


def trato_libre(texto: str) -> tuple[str, str] | None:
    """Cualquier denominación (Héctor 15-dic: 'deja abierto todo el abanico'): 'licenciada' → ('licenciada', 'f'),
    'enfermero' → ('enfermero', 'm'), 'nutricionista' → ('nutricionista', ''). Una o dos palabras."""
    t = " ".join(w for w in _llano(texto).split() if w not in ("el", "la", "de", "como", "me", "dime", "digame",
                                                               "quiero", "que", "llames", "llame", "a", "mi"))
    palabras = t.split()
    if not palabras or len(palabras) > 2 or not all(w.isalpha() for w in palabras):
        return None
    original = " ".join(w for w in (texto or "").lower().split() if _llano(w) in palabras)
    ultima = palabras[-1]
    genero = "" if ultima.endswith("ista") else "f" if ultima.endswith("a") else "m" if ultima.endswith(("o", "or")) else ""
    return original or t, genero


def armar_profesional(tratamiento: str, nombre: str, genero: str = "m") -> str:
    """('señorita', 'María Suárez') → 'la señorita María Suárez'; ('nombre', ...) → 'María Suárez'."""
    nombre = " ".join((nombre or "").split())
    if not tratamiento or tratamiento == SOLO_NOMBRE:
        return nombre
    articulo = "la" if genero == "f" else "el"
    return f"{articulo} {tratamiento} {nombre}"


def de_quien(profesional: str) -> str:
    """'el señor Carlos Concha' → 'del señor Carlos Concha'; 'María Suárez' → 'de María Suárez'."""
    p = (profesional or "").strip()
    if p.lower().startswith("el "):
        return "del " + p[3:]
    return "de " + p


def a_quien(profesional: str) -> str:
    """'el doctor Carlos Concha' → 'al doctor Carlos Concha'; 'la doctora Ana Ríos' → 'a la doctora Ana Ríos'."""
    p = (profesional or "").strip()
    return "al " + p[3:] if p.lower().startswith("el ") else "a " + p


def saludo(ficha: Ficha, momento: str = "Buenos días") -> str:
    """Lo que dice la secretaria al contestar (el cliente lo escucha antes de aprobarlo)."""
    if ficha.saludo:
        return ficha.saludo
    from .asistente import la_asistente
    nombre = f"{ficha.nombre_asistente}, " if ficha.nombre_asistente else ""      # «soy Laura, la asistente…»
    return f"{momento}, soy {nombre}{la_asistente(ficha)} {de_quien(ficha.profesional)}."


def aplicar(ficha: Ficha, *, tratamiento: str | None = None, nombre: str | None = None,
            profesion: str | None = None) -> str:
    """Cambia cómo lo nombran. Devuelve el saludo nuevo para que lo confirme."""
    if profesion is not None:
        clave = _llano(profesion)
        clave = {"ninguna": "otro", "ninguno": "otro", "medica": "medico", "psicologa": "psicologo",
                 "odontologa": "odontologo", "abogada": "abogado", "contadora": "contador",
                 "ingeniera": "ingeniero", "arquitecta": "arquitecto", "empresaria": "empresario"}.get(clave, clave)
        ficha.rubro = clave if clave in PERFILES else "otro"
    if nombre is not None:
        ficha.nombre = " ".join(nombre.split())
    if tratamiento is not None:
        leido = leer_tratamiento(tratamiento) or trato_libre(tratamiento)
        if not leido:
            raise ValueError("Opciones: " + ", ".join(opciones(ficha)))
        ficha.tratamiento, genero = leido
        if genero:
            ficha.genero = genero
    ficha.saludo = ""  # el saludo se arma solo con el trato elegido
    ficha.profesional = armar_profesional(ficha.tratamiento, ficha.nombre, ficha.genero)
    return saludo(ficha)
