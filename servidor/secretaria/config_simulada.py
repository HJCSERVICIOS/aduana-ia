"""La llamada de CONFIGURACIÓN por voz, paso a paso, para el simulador (Héctor 15-dic, 9:01).

En la llamada real la conduce Gemini con las instrucciones de configuracion.py. Aquí se sigue el MISMO
orden con un guion fijo, para probarla sin línea ni clave: el navegador lee en voz alta lo que dice la
secretaria y el cliente responde hablando (micrófono del navegador) o escribiendo. Usa las mismas
funciones que la llamada real (configuracion.elegir_trato / activar / resumen), así que lo que queda
guardado es idéntico. No gasta minutos.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from . import configuracion, tratamiento
from .modelos import Ficha, una_cita
from .profesiones import PERFILES

PROFESIONES = {"medico": "médico", "psicologo": "psicólogo", "odontologo": "odontólogo", "abogado": "abogado",
               "contador": "contador", "ingeniero": "ingeniero", "arquitecto": "arquitecto",
               "empresario": "empresario"}
_FORMAS = {"medico": ("medico", "medica"), "psicologo": ("psicologo", "psicologa"),
          "odontologo": ("odontologo", "odontologa"), "abogado": ("abogado", "abogada"),
          "contador": ("contador", "contadora"), "ingeniero": ("ingeniero", "ingeniera"),
          "arquitecto": ("arquitecto", "arquitecta"), "empresario": ("empresario", "empresaria")}
_FEMENINO = {"medico": "médica", "psicologo": "psicóloga", "odontologo": "odontóloga", "abogado": "abogada",
             "contador": "contadora", "ingeniero": "ingeniera", "arquitecto": "arquitecta", "empresario": "empresaria"}
_SI = ("si", "sí", "claro", "dale", "ya", "ok", "okey", "bueno", "activala", "actívala", "activalo", "por favor",
       "correcto", "esta bien", "está bien", "perfecto", "de acuerdo", "afirmativo", "me parece bien")
_NO = ("no", "nada", "tampoco", "negativo", "mejor no", "no gracias", "desactiva", "no la quiero", "no lo quiero")


def _llano(t: str) -> str:
    t = unicodedata.normalize("NFKD", (t or "").lower())
    return " ".join("".join(c for c in t if not unicodedata.combining(c) and (c.isalnum() or c.isspace())).split())


def si_o_no(texto: str) -> bool | None:
    t = _llano(texto)
    palabras = t.split()
    if not palabras:
        return None
    if palabras[0] == "no" or any(t.startswith(_llano(n)) for n in _NO if n != "no"):
        return False
    if any(t == _llano(s) or t.startswith(_llano(s) + " ") for s in _SI):
        return True
    return None


def leer_profesion(texto: str) -> tuple[str, str] | None:
    """'soy médica' → ('medico', 'f'); 'ninguna' → ('otro', '')."""
    t = _llano(texto)
    if re.search(r"\b(ninguna|ninguno|no tengo|sin profesion)\b", t):
        return "otro", ""
    for clave, (masc, fem) in _FORMAS.items():
        if re.search(rf"\b{fem}s?\b", t):
            return clave, "f"
        if re.search(rf"\b{masc}s?\b", t):
            return clave, ""
    if re.search(r"\bdoctor(a)?\b", t):
        return "medico", "f" if "doctora" in t else ""
    return None


def leer_trato(texto: str, ficha: Ficha) -> str | None:
    t = _llano(texto)
    if re.search(r"\b(profesion|titulo)\b", t):
        return "título"
    if "nombre" in t:
        return "nombre"
    for palabra in sorted(set(tratamiento.opciones(ficha)) | {"señor", "señora", "señorita"}, key=len, reverse=True):
        if re.search(rf"\b{_llano(palabra)}\b", t) and palabra != "solo mi nombre":
            return palabra
    for p in PERFILES.values():
        for titulo in (p.titulo_f, p.titulo_m):
            if re.search(rf"\b{_llano(titulo)}\b", t):
                return titulo
    return None


def leer_nombre(texto: str) -> str:
    t = re.sub(r"(?i)^\s*(me llamo|mi nombre es|soy|es)\s+", "", (texto or "").strip())
    particulas = {"de", "del", "la", "las", "los", "y"}
    return " ".join(w.lower() if w.lower() in particulas else (w.capitalize() if w.islower() else w)
                    for w in re.sub(r"[.,;!¿?¡]", " ", t).split())


_NO_TENGO = re.compile(r"\b(no tengo|ninguna|ninguno|sin profesion|no)\b")


def leer_profesion_libre(texto: str) -> tuple[str, str, str] | None:
    """Cualquier profesión (Héctor 15-dic): ('medico', 'f', 'médica'), ('otro', 'f', 'enfermera'), ('otro', '', '')."""
    t = _llano(texto)
    if not t:
        return None
    conocida = leer_profesion(texto)
    if conocida and conocida[0] != "otro":
        clave, gen = conocida
        return clave, gen, (_FEMENINO.get(clave, "") if gen == "f" else PROFESIONES.get(clave, ""))
    if _NO_TENGO.fullmatch(t) or _NO_TENGO.match(t) and len(t.split()) <= 3:
        return "otro", "", ""
    limpio = re.sub(r"(?i)^\s*(yo\s+)?(soy|es|mi profesion es|trabajo de|trabajo como)\s+(un\s+|una\s+)?", "",
                    (texto or "").strip(" .,!¡¿?"))
    palabras = [w for w in re.split(r"[\s,.]+", limpio) if w][:3]
    if not palabras:
        return None
    nombre = " ".join(palabras).lower()
    ultima = _llano(palabras[-1])
    gen = "" if ultima.endswith("ista") else "f" if ultima.endswith("a") else ""
    return "otro", gen, nombre


@dataclass
class Conversacion:
    """Estado de una llamada de configuración simulada."""
    paso: str = "inicio"
    i: int = 0                                  # habilidad que se está ofreciendo
    dialogo: list[dict] = field(default_factory=list)
    terminada: bool = False
    orden: str = ""                             # indicación del jefe que el simulador debe ejecutar

    def dice(self, quien: str, texto: str):
        self.dialogo.append({"de": quien, "texto": texto})


def empezar(ficha: Ficha) -> Conversacion:
    c = Conversacion()
    c.dice("secretaria", "Hola, soy su secretaria personal. Le haré unas preguntas cortas para configurarme.")
    c.dice("secretaria", "Indique su profesión. Si no tiene, diga «no tengo».")
    c.paso = "profesion"
    return c


def _ofrecer(c: Conversacion, ficha: Ficha):
    h = configuracion.HABILIDADES[c.i]
    pregunta = "" if h.clave == "citas" else " ¿Está de acuerdo?"
    c.dice("secretaria", f"{configuracion.oferta(h, ficha)}{pregunta}")


def _es_no_mas(texto: str) -> bool:
    t = _llano(texto)
    return si_o_no(texto) is False or bool(re.fullmatch(r"(nada|nada mas|eso es todo|es todo|ninguna|listo|"
                                                        r"no gracias|nada gracias|ya esta|chau|adios)( gracias)?", t))


def _terminar(c: Conversacion, ficha: Ficha):
    c.dice("secretaria", configuracion.resumen(ficha).replace("🎙️ ", ""))
    c.dice("secretaria", "También se lo mando por WhatsApp. ¡Gracias, que tenga buen día!")
    c.paso, c.terminada = "fin", True


def responder(c: Conversacion, ficha: Ficha, texto: str) -> Conversacion:
    """Avanza un paso con lo que respondió el cliente. Devuelve la misma conversación con lo nuevo."""
    c.dice("cliente", texto)
    c.orden = ""
    if c.paso == "profesion":
        p = leer_profesion_libre(texto)
        if not p:
            c.dice("secretaria", "Disculpe, no le entendí. Dígame su profesión, o «no tengo».")
            return c
        clave, gen, nombre_prof = p
        configuracion.elegir_trato(ficha, profesion=clave, genero=gen or None)
        ficha.profesion = nombre_prof
        c.dice("secretaria", (f"Perfecto, anotado: {nombre_prof}." if nombre_prof else "Perfecto, anotado: sin profesión.")
               + " ¿Cuál es su nombre?")
        c.paso = "nombre"
        return c
    if c.paso == "nombre":
        nombre = leer_nombre(texto)
        if not nombre:
            c.dice("secretaria", "¿Me repite su nombre, por favor?")
            return c
        ficha.nombre = nombre
        if len(nombre.split()) >= 2:        # dijo nombre y apellido de una vez
            return _confirmar_nombre(c, ficha)
        c.dice("secretaria", "¿Y su apellido?")
        c.paso = "apellido"
        return c
    if c.paso == "apellido":
        apellido = leer_nombre(texto)
        if not apellido:
            c.dice("secretaria", "¿Me repite su apellido, por favor?")
            return c
        ficha.nombre = f"{ficha.nombre} {apellido}".strip()
        return _confirmar_nombre(c, ficha)
    if c.paso == "confirmar_nombre":
        r = si_o_no(texto)
        if r is None and len(leer_nombre(texto).split()) >= 2:   # en vez de "no", dijo el nombre bien
            ficha.nombre = leer_nombre(texto)
            return _confirmar_nombre(c, ficha)
        if r is None:
            c.dice("secretaria", f"¿Su nombre es {ficha.nombre}? Dígame sí o no.")
            return c
        if not r:
            c.dice("secretaria", "Disculpe. Dígame su nombre y apellido otra vez, por favor.")
            c.paso = "nombre"
            return c
        return _preguntar_trato(c, ficha)
    if c.paso == "trato":
        elegido = leer_trato(texto, ficha) or texto
        try:
            saludo = configuracion.elegir_trato(ficha, tratamiento_elegido=elegido, nombre=ficha.nombre)
        except ValueError:
            c.dice("secretaria", "No le entendí. Por ejemplo: doctor, ingeniera, licenciado, señor, señora, "
                                 "o solo su nombre.")
            return c
        c.dice("secretaria", f"Así voy a contestar sus llamadas: «{saludo}» ¿Le parece bien?")
        c.paso = "aprobar_saludo"
        return c
    if c.paso == "aprobar_saludo":
        r = si_o_no(texto)
        if r is None:
            c.dice("secretaria", "¿Le parece bien así, sí o no?")
            return c
        if not r:
            c.paso = "trato"
            c.dice("secretaria", "Dígame entonces cómo quiere que se le denomine.")
            return c
        c.dice("secretaria", "Perfecto. Ahora le cuento lo que sé hacer.")
        c.paso, c.i = "habilidad", 0
        _ofrecer(c, ficha)
        return c
    if c.paso == "habilidad":
        if "todas" in _llano(texto):
            for h in configuracion.HABILIDADES[c.i:]:
                configuracion.activar(ficha, h.clave, True)
            c.i = len(configuracion.HABILIDADES)
            c.dice("secretaria", "Listo, activé todas.")
        else:
            h = configuracion.HABILIDADES[c.i]
            r = si_o_no(texto)
            if h.clave == "citas":
                t = _llano(texto)
                r = (True if re.search(r"\b(sola|usted misma|tu misma|agendala|agendelas|agendalas)\b", t)
                     else False if re.search(r"\b(consult|preguntame|pregunteme|avisame|aviseme)", t) else r)
            if r is None:
                if h.clave == "citas":   # Héctor: ser redundante con la agenda
                    c.dice("secretaria", f"Se lo explico otra vez: yo manejo su agenda y necesito sus órdenes. "
                                         f"Cuando alguien me pida {una_cita(ficha)}, ¿la agendo yo sola o se la "
                                         "consulto a usted primero?")
                    return c
                c.dice("secretaria", f"Le explico: sirve para «{configuracion.corto(h, ficha).lower()}». "
                                     "¿Está de acuerdo, sí o no?")
                return c
            if r is False and h.clave in configuracion.CON_HORA:   # Héctor 22:45: ofrecer otro horario
                c.dice("secretaria", "¿A qué hora prefiere que se lo mande? Por ejemplo, a las 6 de la tarde o a las "
                                     "11 de la noche. Si no lo quiere, diga «ninguna».")
                c.paso = "hora"
                return c
            configuracion.activar(ficha, h.clave, r)
            if h.clave == "citas":
                c.dice("secretaria", "Perfecto: las agendo yo y le aviso." if r else
                       "Entendido: antes de confirmar cada una se la consulto, para que me diga la hora, el lugar "
                       "y el motivo.")
            else:
                c.dice("secretaria", "Activada." if r else "Entendido, no la activo.")
            c.i += 1
        if c.i < len(configuracion.HABILIDADES):
            _ofrecer(c, ficha)
            return c
        return _cerrar_habilidades(c, ficha)
    if c.paso == "hora":
        h = configuracion.HABILIDADES[c.i]
        hhmm = configuracion.leer_hora(texto)
        if hhmm:
            configuracion.activar(ficha, h.clave, True, hhmm)
            c.dice("secretaria", f"Listo: se lo mando a las {configuracion.decir_hhmm(hhmm)}.")
        elif si_o_no(texto) is False or re.search(r"ningun|no lo quiero|nada", _llano(texto)):
            configuracion.activar(ficha, h.clave, False)
            c.dice("secretaria", "Entendido, no se lo mando.")
        else:
            c.dice("secretaria", "No le entendí la hora. Dígame, por ejemplo, «a las 7 de la noche», o «ninguna».")
            return c
        c.i += 1
        c.paso = "habilidad"
        if c.i < len(configuracion.HABILIDADES):
            _ofrecer(c, ficha)
            return c
        return _cerrar_habilidades(c, ficha)
    if c.paso == "ordenes":
        if _es_no_mas(texto):
            _terminar(c, ficha)
        else:
            c.orden = texto          # el simulador la ejecuta y contesta con lo que anotó
        return c
    c.dice("secretaria", "La configuración ya terminó. Para cambiar algo, vuelva a escribir «configurar».")
    return c


def _cerrar_habilidades(c: Conversacion, ficha: Ficha) -> Conversacion:
    c.dice("secretaria", configuracion.EMERGENCIAS)
    c.dice("secretaria", configuracion.recordatorio_agenda(ficha))
    ficha.configurada = True
    c.dice("secretaria", "Por último, ¿quiere dejarme alguna indicación? Por ejemplo: «María del Carmen tiene "
                         "cita médica el jueves a las 10», un recado o un pendiente. Si no, diga «no».")
    c.paso = "ordenes"
    return c


def _confirmar_nombre(c: Conversacion, ficha: Ficha) -> Conversacion:
    c.dice("secretaria", f"Anotado: {ficha.nombre}. ¿Es correcto?")
    c.paso = "confirmar_nombre"
    return c


def _preguntar_trato(c: Conversacion, ficha: Ficha) -> Conversacion:
    c.dice("secretaria", "¿Cómo quiere que se le denomine? Por ejemplo: doctor, ingeniero, licenciada, señor, "
                         "señora, o solo su nombre.")
    c.paso = "trato"
    return c
