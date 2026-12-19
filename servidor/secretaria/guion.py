"""Vocabulario por rubro y especialidad: el guion de configuración que aprobó Héctor (16-dic 03:58).

Archivo de referencia: «Guion de configuración de Secretaria VIP (corregido).docx» en los archivos del proyecto.
Cada rubro tiene sus palabras: un médico tiene CITAS con PACIENTES; un ingeniero, REUNIONES con CLIENTES.
Con esto la secretaria arma sus frases en la configuración, en la llamada y en los WhatsApp.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .modelos import Ficha


def _llano(t: str) -> str:
    t = unicodedata.normalize("NFD", (t or "").lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


@dataclass(frozen=True)
class Vocabulario:
    grupo: str
    contactos: str            # pacientes, clientes…
    compromisos: str          # citas, sesiones, reuniones…
    una: str                  # "una cita", "una sesión", "una reunión"
    ejemplo_recado: str       # para la función de recados por nombre y apellido
    otras_empresas: str       # quiénes lo buscan por negocios
    de_quien: str = "su paciente"


VOCABULARIO: dict[str, Vocabulario] = {v.grupo: v for v in (
    Vocabulario("salud", "pacientes", "citas", "una cita",
                "le recuerde pasar por sus análisis el miércoles a las 3",
                "laboratorios, visitadores médicos, clínicas y proveedores"),
    Vocabulario("psicologia", "pacientes", "sesiones", "una sesión",
                "le recuerde que su sesión pasa al jueves a las 6", "clínicas y otras instituciones"),
    Vocabulario("derecho", "clientes", "citas", "una cita",
                "le diga que pase a firmar el miércoles a las 3",
                "empresas y personas que buscan sus servicios", "su cliente"),
    Vocabulario("contabilidad", "clientes", "reuniones", "una reunión",
                "le recuerde traer sus facturas el miércoles a las 3",
                "empresas y personas que buscan sus servicios", "su cliente"),
    Vocabulario("ingenieria", "clientes", "reuniones", "una reunión",
                "le diga que los planos están listos para el miércoles a las 3",
                "proveedores, contratistas y empresas", "su cliente"),
    Vocabulario("empresa", "clientes, proveedores y socios", "reuniones", "una reunión",
                "le diga que su cotización sale el miércoles a las 3",
                "proveedores, distribuidores y nuevos clientes", "su cliente"),
    Vocabulario("comercio", "clientes y proveedores", "pedidos", "un pedido",
                "le diga que su pedido llega el miércoles a las 3",
                "proveedores, distribuidores y nuevos clientes", "su cliente"),
    Vocabulario("educacion", "alumnos y padres de familia", "reuniones", "una reunión",
                "le diga que la reunión de padres es el miércoles a las 3",
                "instituciones y empresas", "la mamá de su alumno"),
    Vocabulario("hogar", "familiares y amigos", "compromisos", "un compromiso",
                "le diga que el almuerzo es el domingo a la 1",
                "empresas o personas que lo buscan por negocios", "su familiar"),
)}

_GRUPO_DE_RUBRO = {"medico": "salud", "odontologo": "salud", "psicologo": "psicologia", "abogado": "derecho",
                   "contador": "contabilidad", "ingeniero": "ingenieria", "arquitecto": "ingenieria",
                   "empresario": "empresa"}
# Profesiones libres que caen en un grupo por su nombre
_PISTAS = (
    ("salud", r"enfermer|nutricion|obstetr|pediatr|geriatr|fisioterap|tecnolog\w* medic|medic|odontolog|dentist|"
              r"cardiolog|oftalmolog|ginecolog|traumatolog|veterinari|quimico farmaceutic|farmaceutic"),
    ("psicologia", r"psicolog|psiquiatr|terapeut"),
    ("derecho", r"abogad|notari|procurador"),
    ("contabilidad", r"contador|contable|tributari|auditor"),
    ("ingenieria", r"ingenier|arquitect|residente de obra|maestro de obra"),
    ("educacion", r"profesor|docente|director|tutor|maestr"),
    ("comercio", r"comercian|tienda|bodega|restauran|negocio|vendedor|emprendedor"),
    ("empresa", r"empresari|gerente|administrador"),
)


def grupo(f: Ficha) -> str:
    if f.rubro in _GRUPO_DE_RUBRO:
        return _GRUPO_DE_RUBRO[f.rubro]
    t = _llano(f.profesion)
    for g, patron in _PISTAS:
        if re.search(patron, t):
            return g
    return "hogar"


def vocab(f: Ficha) -> Vocabulario:
    return VOCABULARIO[grupo(f)]


# Especialidad (Héctor 16-dic 02:53–02:54): una sola pregunta, sin subespecialidades; sirve para que la
# secretaria sepa quién lo llama y de qué se habla.
ESPECIALIDADES = {
    "medico": "cardiólogo, oftalmólogo, pediatra, ginecólogo, traumatólogo o medicina general",
    "enfermero": "geriátrico, de emergencias, de cuidados intensivos, pediátrico o de atención a domicilio",
    "odontologo": "ortodoncista, endodoncista u odontopediatra",
    "psicologo": "clínico, de pareja, infantil u organizacional",
    "abogado": "penalista, civil, laboral, de familia, tributario o corporativo",
    "ingeniero": "civil, de sistemas, electrónico, mecánico, metalmecánico, industrial o de minas",
    "contador": "contador público colegiado, perito contable, auditor o tributarista",
    "empresa": "ferretería, textil, publicidad, electrónica, restaurante, transporte, construcción o importaciones",
}
_ESPECIALIDADES_F = {"medico": "cardióloga, oftalmóloga, pediatra, ginecóloga, traumatóloga o medicina general",
                     "odontologo": "ortodoncista, endodoncista u odontopediatra",
                     "psicologo": "clínica, de pareja, infantil u organizacional",
                     "ingeniero": "civil, de sistemas, electrónica, mecánica, metalmecánica, industrial o de minas"}


def _clave_especialidad(f: Ficha) -> str:
    if f.rubro == "arquitecto":
        return ""
    if f.rubro in ESPECIALIDADES:
        return f.rubro
    t = _llano(f.profesion)
    if re.search(r"enfermer", t):
        return "enfermero"
    if f.rubro == "empresario" or grupo(f) in ("empresa", "comercio"):
        return "empresa"
    return ""


def pregunta_especialidad(f: Ficha) -> str:
    """'' = no se pregunta (arquitecto, profesión libre)."""
    clave = _clave_especialidad(f)
    if not clave:
        return ""
    if clave == "empresa":
        negocio = "su negocio" if grupo(f) == "comercio" else "su empresa"
        return f"¿A qué se dedica {negocio}? Por ejemplo: {ESPECIALIDADES['empresa']}."
    ejemplos = _ESPECIALIDADES_F.get(clave, ESPECIALIDADES[clave]) if f.genero == "f" else ESPECIALIDADES[clave]
    if clave == "enfermero" and f.genero == "f":
        ejemplos = ejemplos.replace("geriátrico", "geriátrica").replace("pediátrico", "pediátrica")
    return f"¿Cuál es su especialidad? Por ejemplo: {ejemplos}."


def leer_especialidad(texto: str) -> str | None:
    """'' = no tiene o no quiere decirla; None = no se entendió."""
    t = _llano(texto).strip(" .,!")
    if not t:
        return None
    if re.fullmatch(r"(no|ninguna|ninguno|no tengo|no tengo especialidad|no quiero decir|paso|siguiente|"
                    r"general|ninguna en especial|no gracias)( gracias)?", t):
        return "medicina general" if t == "general" else ""
    limpio = re.sub(r"(?i)^\s*(soy|es|mi especialidad es|me dedico a|nos dedicamos a|a la|al|a|la|el|en)\s+", "",
                    (texto or "").strip(" .,!¡¿?"))
    limpio = re.sub(r"(?i)^(soy|es)\s+", "", limpio).strip()
    return limpio.lower()[:60] or None


# Ejemplo del paso 2 (Héctor: con ejemplos y, a ella, en femenino)
def pregunta_profesion(f: Ficha) -> str:
    if f.genero == "f":
        ej = ("¿Es usted profesional? Le doy un ejemplo: abogada, doctora, psiquiatra. ¿O es comerciante, "
              "enfermera, contadora? ¿O es usted una persona de profesión libre?")
    else:
        ej = ("¿Es usted profesional? Le doy un ejemplo: abogado, doctor, psiquiatra. ¿O es comerciante, "
              "enfermero, contador? ¿O es usted una persona de profesión libre?")
    expl = ("Ahora le pregunto a qué se dedica, para hablarle a la gente que {lo} llama con las palabras de su trabajo: "
            "por ejemplo, a un médico lo llaman sus pacientes para una cita, y a un ingeniero sus clientes para una "
            "reunión.").replace("{lo}", "la" if f.genero == "f" else "lo")
    return f"{expl} {ej}"
