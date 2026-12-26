"""Lo que el VENDEDOR (visitador médico) hace por WhatsApp, sin app ni panel (Héctor 15-dic, 9:00).

Escribe al WhatsApp de la empresa desde SU celular (con ese celular se le reconoce):
  alta Juan Guevara, ingeniero, 987654321, 41234567   → registra al cliente (nombre y apellido, profesión,
                                                        celular, DNI; en cualquier orden). El cliente elige
                                                        plan, paga y le llega su código (activacion.py).
  mi cuenta                                            → sus clientes del mes, ventas, renovaciones y por cobrar.
  ayuda                                                → esta lista.
Nunca ve llamadas ni recados de sus clientes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .config_simulada import leer_profesion
from .profesiones import perfil

AYUDA = ("Puede escribirme:\n"
         "• «alta Nombre Apellido, profesión, celular, DNI» → registro a su cliente y le mando los planes para pagar\n"
         "   Ej.: alta Juan Guevara, ingeniero, 987654321, 41234567\n"
         "• «mi cuenta» → lo que ganó, lo que tiene por cobrar y el estado de sus clientes\n"
         "• «mis clientes» → quién está al día, quién debe su mes y quién tiene una recarga por pagar")


@dataclass
class Alta:
    nombre: str
    rubro: str
    genero: str
    celular: str
    dni: str


def leer_alta(texto: str) -> Alta | str:
    """Devuelve el Alta o un texto con lo que falta."""
    cuerpo = re.sub(r"(?i)^\s*(alta|registrar|registro)\s*:?\s*", "", texto or "")
    cuerpo = re.sub(r"(?i)\b(dni|cel|celular|tel[eé]fono|n[uú]mero|nro)\b\.?:?", " ", cuerpo)
    celular, dni = _numeros(cuerpo)
    resto = re.sub(r"\+?\d[\d\s]*", " ", cuerpo)
    partes = [p.strip() for p in re.split(r"[,;\n]", resto) if p.strip()]
    rubro, genero, nombre_partes = "otro", "", []
    for p in partes:
        leido = leer_profesion(p) if len(p.split()) <= 3 else None
        if leido and rubro == "otro":
            rubro, genero = leido
        else:
            nombre_partes.append(p)
    nombre = " ".join(" ".join(nombre_partes).split())
    falta = [x for x, v in (("nombre y apellido", len(nombre.split()) >= 2), ("celular (9 dígitos)", celular),
                            ("DNI (8 dígitos)", dni)) if not v]
    if falta:
        return "Me falta: " + ", ".join(falta) + ".\nEj.: alta Juan Guevara, ingeniero, 987654321, 41234567"
    if not genero:   # el género lo da el nombre (Héctor 23:34: María → ingeniera)
        from .llamada_simulada import senor_o_senora
        genero = "f" if senor_o_senora(nombre) == "señora" else "m"
    return Alta(nombre, rubro, genero, celular, dni)


def _numeros(texto: str) -> tuple[str, str]:
    """Celular (9 dígitos, empieza en 9; acepta +51 y espacios) y DNI (8 dígitos)."""
    grupos = re.findall(r"\d+", texto)
    celular = dni = ""
    i = 0
    while i < len(grupos):
        g = grupos[i]
        if len(g) == 11 and g.startswith("51") and g[2] == "9" and not celular:
            celular = g[2:]
        elif len(g) == 9 and g.startswith("9") and not celular:
            celular = g
        elif len(g) == 8 and not dni:
            dni = g
        elif len(g) <= 4:   # "987 111 222" o "+51 955 444 333": se juntan los pedazos
            junto, j = "", i
            while j < len(grupos) and len(grupos[j]) <= 4 and len(junto) < 11:
                junto += grupos[j]
                j += 1
                d = junto[2:] if junto.startswith("51") and len(junto) == 11 else junto
                if len(d) == 9 and d.startswith("9") and not celular:
                    celular, i = d, j - 1
                    break
        i += 1
    return celular, dni


def ficha_de_alta(a: Alta, codigo_vendedor: str) -> dict:
    """Datos para POST /secretaria/fichas: con profesión se le nombra con su título; si no, por su nombre."""
    p = perfil(a.rubro)
    trato = p.titulo(a.genero) if a.rubro not in ("otro", "empresario") else "nombre"
    return {"cliente_id": "cli-" + a.celular, "negocio": a.nombre, "nombre": a.nombre, "rubro": a.rubro,
            "tratamiento": trato, "genero": a.genero, "movil": a.celular, "dni": a.dni,
            "vendedor": codigo_vendedor, "plan": "por_pagar"}
