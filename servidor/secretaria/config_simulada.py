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

from . import asistente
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
    j: int = 0                                  # pago que se está preguntando
    pago_si: bool = False                       # dijo que sí, falta el día

    def dice(self, quien: str, texto: str):
        self.dialogo.append({"de": quien, "texto": texto})


def empezar(ficha: Ficha) -> Conversacion:
    c = Conversacion()
    c.dice("secretaria", "Hola, soy su secretaria personal. Le haré unas preguntas cortas para configurarme.")
    c.dice("secretaria", "¿Cuál es su nombre y apellido?")
    c.paso = "nombre"
    return c


def _ejemplos_profesion(ficha: Ficha) -> str:
    """Héctor 15-dic 23:34: con ejemplos y en el género de su nombre, para que no suene discriminatorio."""
    if ficha.genero == "f":
        return "¿Es usted empresaria, comerciante, ingeniera, arquitecta, médica, abogada, contadora…? O, si no, «ninguna»."
    return "¿Es usted empresario, comerciante, ingeniero, arquitecto, médico, abogado, contador…? O, si no, «ninguna»."


def _femenino_libre(p: str) -> str:
    """'enfermero' → 'enfermera', 'profesor' → 'profesora'; 'comerciante', 'dentista' quedan igual."""
    palabras = p.split()
    if not palabras:
        return p
    w = palabras[0]
    if w.endswith("o"):
        w = w[:-1] + "a"
    elif w.endswith("or"):
        w += "a"
    return " ".join([w] + palabras[1:])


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
            c.dice("secretaria", "Disculpe, no le entendí. " + _ejemplos_profesion(ficha))
            return c
        clave, _, nombre_prof = p
        # el género lo da su nombre (María → ingeniera), no la palabra que dijo
        if ficha.genero == "f":
            nombre_prof = _FEMENINO.get(clave, "") if clave != "otro" else _femenino_libre(nombre_prof)
        elif clave != "otro":
            nombre_prof = PROFESIONES.get(clave, nombre_prof)
        configuracion.elegir_trato(ficha, profesion=clave, genero=ficha.genero)
        ficha.profesion = nombre_prof
        c.dice("secretaria", f"Perfecto, anotado: {nombre_prof}." if nombre_prof else "Perfecto, anotado.")
        return _preguntar_trato(c, ficha)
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
        from .llamada_simulada import senor_o_senora
        ficha.genero = "f" if senor_o_senora(ficha.nombre) == "señora" else "m"
        c.dice("secretaria", "Excelente. " + asistente.PREGUNTA)
        c.paso = "asistente"
        return c
    if c.paso == "asistente":
        quien = asistente.leer(texto)
        if not quien:
            c.dice("secretaria", "Disculpe, ¿mujer u hombre?")
            return c
        c.dice("secretaria", asistente.elegir(ficha, quien) + " " + _ejemplos_profesion(ficha))
        c.paso = "profesion"
        return c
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
                                         f"Cuando alguien me pida {una_cita(ficha)}, ¿la agendo yo {asistente.g(ficha, 'sola', 'solo')} o se la "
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
            if h.clave == "cumpleanos" and r:
                c.dice("secretaria", "Perfecto. ¿Me dice el cumpleaños de algún familiar o amigo? Por ejemplo: «mi "
                                     "mamá, el 3 de mayo». Si prefiere después, diga «después».")
                c.paso = "cumple"
                return c
            if h.clave == "pagos" and r:     # Héctor 22:50: uno por uno, sí/no y qué día
                c.dice("secretaria", "Perfecto. Le voy a preguntar por sus pagos, uno por uno.")
                c.paso, c.j = "pagos", 0
                return _preguntar_pago(c)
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
    if c.paso == "cumple":
        from . import cumpleanos
        dato = cumpleanos.leer(texto, suelto=True)
        if dato:
            c.dice("secretaria", cumpleanos.anotar(ficha, *dato)[2:] + ". ¿Otro?")
            return c
        if _es_no_mas(texto) or re.search(r"despues|luego|otro dia|mas tarde", _llano(texto)):
            c.dice("secretaria", "Listo. De a pocos le iré pidiendo más fechas.")
            c.paso = "habilidad"
            c.i += 1
            if c.i < len(configuracion.HABILIDADES):
                _ofrecer(c, ficha)
                return c
            return _cerrar_habilidades(c, ficha)
        c.dice("secretaria", "No le entendí la fecha. Dígame, por ejemplo: «mi hermana Rosa, el 12 de marzo».")
        return c
    if c.paso == "pagos":
        return _responder_pago(c, ficha, texto)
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


def _de(cosa: str) -> str:
    return "del " + cosa[3:] if cosa.startswith("el ") else "de " + cosa


def _preguntar_pago(c: Conversacion) -> Conversacion:
    from .pagos_mes import COMUNES
    if c.j < len(COMUNES):
        c.dice("secretaria", f"¿Le recuerdo {COMUNES[c.j][1]}? Si es sí, dígame qué día del mes lo paga.")
    else:
        c.dice("secretaria", "¿Qué otros pagos desea que le recuerde y en qué fecha los paga? Se los recuerdo un "
                             "día antes. Por ejemplo: «el gimnasio el 20». Si no hay más, diga «no».")
    return c


def _responder_pago(c: Conversacion, ficha: Ficha, texto: str) -> Conversacion:
    from .pagos_mes import COMUNES
    t = _llano(texto)
    m = re.search(r"\b(\d{1,2})\b", t)
    dia = int(m.group(1)) if m and 1 <= int(m.group(1)) <= 31 else None
    if c.j >= len(COMUNES):                    # «otro pago»: texto libre con su día
        if _es_no_mas(texto) and not dia:
            c.dice("secretaria", f"Listo. Y el sueldo de {asistente.su_secretaria(ficha)} se lo recuerdo yo {asistente.g(ficha, 'sola', 'solo')}, unos días antes.")
            c.paso = "habilidad"
            c.i += 1
            if c.i < len(configuracion.HABILIDADES):
                _ofrecer(c, ficha)
                return c
            return _cerrar_habilidades(c, ficha)
        if not dia:
            c.dice("secretaria", "¿Qué día del mes lo paga?")
            return c
        que = re.sub(r"(?i)\b(el\s+)?(d[ií]a\s+)?\d{1,2}\b|\bde cada mes\b|\bcada\b", "", texto).strip(" ,.")
        que = re.sub(r"(?i)^(s[ií],?\s*)?(el pago de(l)?|pagar|pago( de(l)?)?)\s*", "", que).strip()
        c.dice("secretaria", configuracion.anotar_pago(ficha, dia, "pagar " + que if que else "su pago")[2:] + ". ¿Otro más?")
        return c
    if re.search(r"no (me )?acuerdo|no (lo )?se\b|no recuerdo|no tengo la fecha|despues te digo|luego le digo", t):
        if COMUNES[c.j][0] not in ficha.pagos_sin_fecha:      # Héctor 22:51: mañana se la vuelvo a pedir
            ficha.pagos_sin_fecha.append(COMUNES[c.j][0])
        ficha.habilidades["pagos"] = True
        c.dice("secretaria", f"No se preocupe: mañana le recuerdo que me dé la fecha {_de(COMUNES[c.j][1])}.")
        c.j += 1
        c.pago_si = False
        return _preguntar_pago(c)
    r = si_o_no(texto)
    if r is False and not dia:
        c.j += 1
        c.pago_si = False
        return _preguntar_pago(c)
    if dia:
        configuracion.anotar_pago(ficha, dia, COMUNES[c.j][2])
        c.dice("secretaria", f"Anotado: el {dia} de cada mes.")
        c.j += 1
        c.pago_si = False
        return _preguntar_pago(c)
    if r or c.pago_si:
        c.pago_si = True
        c.dice("secretaria", "¿Qué día del mes lo paga? Si no se acuerda, dígame «no me acuerdo» y mañana se lo "
                             "vuelvo a preguntar.")
        return c
    c.dice("secretaria", f"¿Le recuerdo {COMUNES[c.j][1]}? Dígame sí y el día, o no.")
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
    titulo = (ficha.profesion + ", ") if ficha.profesion and len(ficha.profesion.split()) == 1 else ""
    if ficha.genero == "f":
        ej = f"{titulo}doctora, licenciada, señora, señorita"
    else:
        ej = f"{titulo}doctor, licenciado, señor"
    c.dice("secretaria", f"¿Cómo quiere que se le denomine? Por ejemplo: {ej}, o solo su nombre.")
    c.paso = "trato"
    return c
