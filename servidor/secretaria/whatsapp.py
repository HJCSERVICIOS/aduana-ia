"""Órdenes que el profesional manda por WhatsApp (n8n las reenvía a la API).

Sin IA, para que no cueste nada. Formatos:
  recado Carmen: tu sentencia sale el martes
  recado Carmen 987654321: tu sentencia sale el martes
  recado Carmen clave gato: tu sentencia sale el martes   (si llama de otro número)
  aviso: hoy estoy en audiencia hasta las 3               (para todos los que llamen)
  aviso borrar
  recados                                                 (lista los pendientes)
  borrar recado Carmen
  minutos                                                 (cuánto queda del plan)
  hecho Carmen                                            (ya hice la llamada pendiente)
  resumen | agenda                                        (resumen de hoy | agenda de hoy)
  llámame señorita | llámame por mi nombre                (cómo te nombra la secretaria)
  mi nombre: María Suárez                                 (tu nombre para el saludo)
  mi profesión: ingeniera | sin profesión
  escuchar saludo                                         (te manda una nota de voz con el saludo)
Todo lo demás (y las notas de voz) lo entiende Gemini: ver voz.py.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.almacen import normalizar

_RECADO = re.compile(
    r"^\s*recado\s+(?P<nombre>[^:]+?)(?:\s+(?P<numero>\+?[\d\s]{9,15}))?(?:\s+clave\s+(?P<clave>[^:]+?))?\s*:\s*(?P<texto>.+)$",
    re.IGNORECASE | re.DOTALL,
)


@dataclass
class Orden:
    tipo: str  # recado | aviso | aviso_borrar | listar | borrar | minutos | hecho | resumen | agenda | desconocida
    datos: dict = field(default_factory=dict)


def interpretar(texto: str) -> Orden:
    t = (texto or "").strip()
    bajo = t.lower()
    m = _RECADO.match(t)
    if m:
        return Orden("recado", {
            "para_nombre": m["nombre"].strip(),
            "para_numero": normalizar(m["numero"] or ""),
            "clave": (m["clave"] or "").strip(),
            "texto": m["texto"].strip(),
        })
    if bajo in ("aviso borrar", "borrar aviso"):
        return Orden("aviso_borrar")
    if bajo.startswith("aviso:"):
        return Orden("aviso", {"texto": t.split(":", 1)[1].strip()})
    if bajo in ("recados", "mis recados"):
        return Orden("listar")
    if bajo.startswith("borrar recado "):
        return Orden("borrar", {"para_nombre": t[len("borrar recado "):].strip()})
    if bajo in ("minutos", "saldo"):
        return Orden("minutos")
    if bajo.startswith(("llámame ", "llamame ")):
        return Orden("trato", {"tratamiento": t.split(" ", 1)[1].strip().removeprefix("por ").removeprefix("solo ")})
    if bajo.startswith("mi nombre"):
        return Orden("trato", {"nombre": t.split(":", 1)[1].strip() if ":" in t else t[len("mi nombre"):].strip().removeprefix("es ").strip()})
    if bajo.startswith(("mi profesión", "mi profesion")):
        return Orden("trato", {"profesion": t.split(":", 1)[1].strip() if ":" in t else t.split(" ", 2)[-1].strip()})
    if bajo in ("sin profesión", "sin profesion", "no tengo profesión", "no tengo profesion"):
        return Orden("trato", {"profesion": "ninguna"})
    if bajo in ("escuchar saludo", "saludo", "mi saludo"):
        return Orden("escuchar_saludo")
    if bajo.startswith("hecho "):
        return Orden("hecho", {"nombre": t[len("hecho "):].strip()})
    if bajo in ("resumen", "agenda"):
        return Orden(bajo)
    return Orden("desconocida")
