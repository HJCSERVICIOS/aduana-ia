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

from . import asistente, guion, recordatorios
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
    if re.search(r"\b(ninguna|ninguno|no tengo|sin profesion|profesion libre|libre)\b", t):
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


_NO_TENGO = re.compile(r"\b(no tengo|ninguna|ninguno|sin profesion|no|profesion libre|libre)\b")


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
    """Estado de una llamada de configuración simulada (guion aprobado por Héctor, 16-dic 03:58)."""
    paso: str = "inicio"
    i: int = 0                                  # función del paso 3 que se está ofreciendo
    dialogo: list[dict] = field(default_factory=list)
    terminada: bool = False
    orden: str = ""                             # indicación del jefe que el simulador debe ejecutar
    j: int = 0                                  # pregunta del triaje / bloque que se está preguntando
    bloques: list[str] = field(default_factory=list)
    historial: list = field(default_factory=list)  # cómo estaba antes de cada respuesta: para «se equivocó»

    def dice(self, quien: str, texto: str):
        self.dialogo.append({"de": quien, "texto": texto})


def empezar(ficha: Ficha) -> Conversacion:
    c = Conversacion()
    c.dice("secretaria", "Hola, soy su secretaria personal. Le haré unas preguntas cortas para configurarme. Si en algún "
                         "momento le entiendo mal, dígame «se equivocó» y volvemos a la pregunta anterior.")
    c.dice("secretaria", "¿Cuál es su nombre y apellido?")
    c.paso = "nombre"
    return c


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


# Si no entendió la respuesta a una función, vuelve a preguntar corto (Héctor: rápido, que no se aburra)
REPREGUNTA = {
    "horario": "¿Le dejo el horario de 8 de la mañana a 6 de la tarde, o me dice otro? Por ejemplo: «de 7 a 7».",
    "recados": "¿Activamos esta función, sí o no?",
    "citas": "Se lo explico otra vez: yo manejo su agenda y necesito sus órdenes. Cuando alguien me pida {una}, "
             "¿la reservo yo o se la consulto a usted primero?",
    "enviar_mensajes": "¿Está de acuerdo, sí o no?",
    "leer_documentos": "¿Activo la lectura de sus fotos, sí o no?",
    "filtro": "¿Las cuelgo automáticamente o las mando al buzón de voz?",
    "bancos": "¿Les pregunto el motivo para su resumen, o las corto?",
    "seguros": "¿Les aplico la misma regla que a los bancos?",
    "empresas": "¿Le parece bien, sí o no?",
    "responder_al_toque": "¿Les respondo de inmediato o espero sus instrucciones?",
    "aviso_inmediato": "¿Le mando un audio al instante, o todo junto en el resumen de la noche?",
    "recordatorios": "¿Le parece bien así, o prefiere otros tiempos? Por ejemplo, 15 minutos antes.",
    "agenda_manana": "¿A qué hora se la mando? Por ejemplo, a las 7, a las 8 o a las 9.",
    "resumen_noche": "¿A qué hora se lo mando? Por ejemplo, a las 6, a las 8 o a las 11 de la noche.",
}


def _ofrecer(c: Conversacion, ficha: Ficha):
    c.dice("secretaria", configuracion.oferta(configuracion.PASO3[c.i], ficha))


def _es_no_mas(texto: str) -> bool:
    t = _llano(texto)
    return si_o_no(texto) is False or bool(re.fullmatch(r"(nada|nada mas|eso es todo|es todo|ninguna|listo|"
                                                        r"no gracias|nada gracias|ya esta|chau|adios|terminemos|"
                                                        r"damos por terminada|terminada|ya terminamos)( gracias)?", t))


def _terminar(c: Conversacion, ficha: Ficha):
    c.dice("secretaria", configuracion.CONTROL + " " + configuracion.privacidad(ficha))
    c.dice("secretaria", "Perfecto. Le acabo de enviar un resumen de toda esta configuración a su WhatsApp. ¡Su "
                         f"asistente virtual está {asistente.g(ficha, 'lista', 'listo')}! Que tenga un excelente día.")
    c.paso, c.terminada = "fin", True


def _siguiente_funcion(c: Conversacion, ficha: Ficha) -> Conversacion:
    c.i += 1
    c.paso = "habilidad"
    if c.i < len(configuracion.PASO3):
        _ofrecer(c, ficha)
        return c
    c.dice("secretaria", configuracion.oferta(configuracion.POR_CLAVE["pagos"], ficha))
    c.paso = "pagos_modo"
    return c


# Héctor 16-dic 04:44: «se equivocó» → vuelve a la pregunta anterior y deshace lo que se anotó con esa respuesta.
_VOLVER = re.compile(r"\b(se equivoco|te equivocaste|se ha equivocado|me equivoque|esta mal|eso esta mal|"
                     r"entendio mal|entendiste mal|no entendio bien|volvamos|vuelve atras|regresa|regresemos|"
                     r"atras|pregunta anterior|corrige eso|corrijamos)\b")


def responder(c: Conversacion, ficha: Ficha, texto: str) -> Conversacion:
    """Avanza un paso con lo que respondió el cliente. Devuelve la misma conversación con lo nuevo."""
    import copy
    if c.paso not in ("fin",) and _VOLVER.search(_llano(texto)) and c.historial:
        c.dice("cliente", texto)
        paso, i, j, bloques, datos, pregunta = c.historial.pop()
        for k, v in datos.items():
            setattr(ficha, k, v)
        c.paso, c.i, c.j, c.bloques, c.orden = paso, i, j, bloques, ""
        c.dice("secretaria", "Disculpe, lo corrijo. " + pregunta)
        return c
    pregunta = next((d["texto"] for d in reversed(c.dialogo) if d["de"] == "secretaria"), "")
    pregunta = pregunta.removeprefix("Disculpe, lo corrijo. ")
    c.historial.append((c.paso, c.i, c.j, list(c.bloques), copy.deepcopy(vars(ficha)), pregunta))
    return _responder(c, ficha, texto)


def _responder(c: Conversacion, ficha: Ficha, texto: str) -> Conversacion:
    c.dice("cliente", texto)
    c.orden = ""
    paso = c.paso
    if paso == "nombre":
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
    if paso == "apellido":
        apellido = leer_nombre(texto)
        if not apellido:
            c.dice("secretaria", "¿Me repite su apellido, por favor?")
            return c
        ficha.nombre = f"{ficha.nombre} {apellido}".strip()
        return _confirmar_nombre(c, ficha)
    if paso == "confirmar_nombre":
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
        c.dice("secretaria", "Excelente. " + asistente.PREGUNTA)
        c.paso = "voz"
        return c
    if paso == "voz":
        quien = asistente.leer(texto)
        if not quien:
            c.dice("secretaria", "Disculpe, ¿voz masculina o voz femenina?")
            return c
        c.dice("secretaria", asistente.elegir(ficha, quien) + " " + asistente.pregunta_nombre(ficha))
        c.paso = "nombre_asistente"
        return c
    if paso == "nombre_asistente":
        n = asistente.leer_nombre(texto)
        if not n:
            c.dice("secretaria", "Disculpe, no le entendí. " + asistente.pregunta_nombre(ficha))
            return c
        c.dice("secretaria", asistente.poner_nombre(ficha, n) + " " + guion.pregunta_profesion(ficha))
        c.paso = "profesion"
        return c
    if paso == "profesion":
        p = leer_profesion_libre(texto)
        if not p:
            c.dice("secretaria", "Disculpe, no le entendí. ¿A qué se dedica? Por ejemplo: médico, abogado, "
                                 "comerciante, contador, o profesión libre.")
            return c
        clave, _, nombre_prof = p
        # el género lo da su nombre (María → ingeniera), no la palabra que dijo
        if ficha.genero == "f":
            nombre_prof = _FEMENINO.get(clave, "") if clave != "otro" else _femenino_libre(nombre_prof)
        elif clave != "otro":
            nombre_prof = PROFESIONES.get(clave, nombre_prof)
        configuracion.elegir_trato(ficha, profesion=clave, genero=ficha.genero)
        ficha.profesion = nombre_prof
        ficha.especialidad = ""
        c.dice("secretaria", f"Perfecto, anotado: {nombre_prof}." if nombre_prof else "Perfecto, anotado.")
        pregunta = guion.pregunta_especialidad(ficha)
        if pregunta:
            c.dice("secretaria", pregunta)
            c.paso = "especialidad"
            return c
        return _preguntar_trato(c, ficha)
    if paso == "especialidad":
        e = guion.leer_especialidad(texto)
        if e is None:
            c.dice("secretaria", guion.pregunta_especialidad(ficha))
            return c
        ficha.especialidad = e
        c.dice("secretaria", f"Perfecto: {ficha.profesion or ''} {e}.".replace("  ", " ").replace(": .", ".")
               if e else "No se preocupe, lo dejamos así.")
        return _preguntar_trato(c, ficha)
    if paso == "trato":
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
    if paso == "aprobar_saludo":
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
    if paso == "habilidad":
        if re.search(r"\btodas\b", _llano(texto)):
            for h in configuracion.PASO3[c.i:]:
                configuracion.activar(ficha, h.clave, True)
            c.i = len(configuracion.PASO3) - 1
            c.dice("secretaria", "Listo, activé todas. Atiendo sus llamadas de " + configuracion.decir_horario(ficha)
                   + "; fuera de ese horario, o si me dice que está de vacaciones, los mando al buzón y le tomo el "
                     "recado, menos las emergencias.")
            return _siguiente_funcion(c, ficha)
        h = configuracion.PASO3[c.i]
        dicho = configuracion.responder(ficha, h.clave, texto)
        if dicho is None:
            c.dice("secretaria", REPREGUNTA.get(h.clave, "¿Está de acuerdo, sí o no?").replace("{una}", una_cita(ficha)))
            return c
        if h.clave == "recados" and ficha.activa("recados"):
            c.dice("secretaria", f"{dicho} ¿Quiere que le envíe ese tipo de avisos por WhatsApp ahora mismo o "
                                 f"prefiere que se lo diga cuando la persona llame?")
            c.paso = "recados_modo"
            return c
        c.dice("secretaria", dicho)
        return _siguiente_funcion(c, ficha)
    if paso == "recados_modo":
        t = _llano(texto)
        if re.search(r"whatsapp|ahora|inmediat|mande|envie|de una|al toque", t):
            ficha.recados_whatsapp = True
            c.dice("secretaria", "Perfecto: se los envío de inmediato por WhatsApp.")
        elif re.search(r"llame|espere|cuando|telefono|por telefono", t):
            ficha.recados_whatsapp = False
            c.dice("secretaria", "Perfecto: se los doy cuando llamen.")
        else:
            c.dice("secretaria", "¿Por WhatsApp ahora mismo, o cuando la persona llame?")
            return c
        return _siguiente_funcion(c, ficha)
    if paso == "pagos_modo":
        t = _llano(texto)
        if re.search(r"poco|cada manana|de a 3|de a tres|despues|otro dia|mas adelante|mananas", t):
            ficha.modo_recordatorios = "pocos"
        elif re.search(r"ahora|ya|de una|configuremos|uno por uno|si\b", t):
            ficha.modo_recordatorios = "ahora"
        elif si_o_no(texto) is False:
            ficha.habilidades["pagos"] = False
            c.dice("secretaria", "Entendido, no le recuerdo pagos.")
            return _cumple(c, ficha)
        else:
            c.dice("secretaria", "¿Los configuramos ahora mismo, o se los voy preguntando cada mañana?")
            return c
        ficha.habilidades["pagos"] = True
        c.paso, c.j = "triaje", 0
        c.dice("secretaria", recordatorios.TRIAJE[0][1])
        return c
    if paso == "triaje":
        r = si_o_no(texto)
        t = _llano(texto)
        if r is None:
            r = True if re.search(r"\b(tengo|trabajo|soy|tenemos|independiente|empresa)\b", t) else None
        if r is None:
            c.dice("secretaria", "¿Sí o no?")
            return c
        ficha.perfil[recordatorios.TRIAJE[c.j][0]] = r
        c.j += 1
        if c.j < len(recordatorios.TRIAJE):
            c.dice("secretaria", recordatorios.TRIAJE[c.j][1])
            return c
        bloques = recordatorios.bloques_que_aplican(ficha)
        if ficha.modo_recordatorios == "pocos":
            ficha.bloques_pendientes = bloques
            c.dice("secretaria", "Perfecto: cada mañana, junto con su agenda, le pregunto unos pocos hasta completar "
                                 "la lista.")
            return _cumple(c, ficha)
        c.bloques, c.j = bloques, 0
        if not bloques:
            return _cumple(c, ficha)
        c.paso = "bloque"
        c.dice("secretaria", recordatorios.pregunta_del_bloque(bloques[0], ficha))
        return c
    if paso == "bloque":
        b = c.bloques[c.j]
        candidatos = recordatorios.items_del_bloque(b, ficha)
        r = recordatorios.leer_respuesta(texto, candidatos)
        if not r:      # dijo un pago de otro bloque («el alquiler el 5»): igual se anota
            otros = [i for i in recordatorios.ITEMS if recordatorios.aplica(i, ficha)
                     and i.clave not in {p.get("clave") for p in ficha.pagos_mes}]
            r = recordatorios.leer_respuesta(texto, otros)
        t = _llano(texto)
        if r:
            c.dice("secretaria", "Anotado: " + "; ".join(recordatorios.anotar(ficha, r)) + ".")
        elif re.search(r"no tengo|ninguno|nada|no aplica|no pago", t):
            recordatorios.anotar(ficha, {i.clave: "no" for i in candidatos})
            c.dice("secretaria", "Entendido, no le aplica.")
        elif si_o_no(texto) is False or re.search(r"siguiente|paso|despues", t):
            c.dice("secretaria", "Bien, seguimos.")
        else:
            c.dice("secretaria", "Disculpe, dígamelo así, por ejemplo: «la luz el 5 y el agua el 10». O «no tengo».")
            return c
        c.j += 1
        if c.j < len(c.bloques):
            c.dice("secretaria", recordatorios.pregunta_del_bloque(c.bloques[c.j], ficha))
            return c
        return _cumple(c, ficha)
    if paso == "cumple":
        from . import cumpleanos
        dato = cumpleanos.leer(texto, suelto=True)
        if dato:
            c.dice("secretaria", cumpleanos.anotar(ficha, *dato)[2:] + ". ¿Otro?")
            return c
        if _es_no_mas(texto) or re.search(r"despues|luego|otro dia|mas tarde", _llano(texto)):
            c.dice("secretaria", "Listo. De a pocos le iré pidiendo más fechas.")
            return _cerrar(c, ficha)
        c.dice("secretaria", "No le entendí la fecha. Dígame, por ejemplo: «mi hermana Rosa, el 12 de marzo».")
        return c
    if paso == "ordenes":
        if _es_no_mas(texto):
            _terminar(c, ficha)
        else:
            c.orden = texto          # el simulador la ejecuta y contesta con lo que anotó
        return c
    c.dice("secretaria", "La configuración ya terminó. Para cambiar algo, vuelva a escribir «configurar».")
    return c


def _cumple(c: Conversacion, ficha: Ficha) -> Conversacion:
    ficha.habilidades.setdefault("cumpleanos", True)
    c.dice("secretaria", "¿Me dice el cumpleaños de algún familiar o amigo? Por ejemplo: «mi mamá, el 3 de mayo». "
                         "Si prefiere después, diga «después».")
    c.paso = "cumple"
    return c


def _cerrar(c: Conversacion, ficha: Ficha) -> Conversacion:
    c.dice("secretaria", f"Y el sueldo de {asistente.su_secretaria(ficha)} se lo recuerdo yo "
                         f"{asistente.g(ficha, 'sola', 'solo')}, unos días antes.")
    c.dice("secretaria", configuracion.EMERGENCIAS + " " + configuracion.recordatorio_agenda(ficha))
    ficha.configurada = True
    c.dice("secretaria", "Antes de finalizar, ¿hay alguna instrucción, recado o pendiente específico que quiera "
                         "dejarme anotado desde ya? Si no, diga «no».")
    c.paso = "ordenes"
    return c


def _confirmar_nombre(c: Conversacion, ficha: Ficha) -> Conversacion:
    from .llamada_simulada import senor_o_senora
    trato = senor_o_senora(ficha.nombre)
    ficha.genero = "f" if trato == "señora" else "m"
    c.dice("secretaria", f"{trato.capitalize()} {ficha.nombre}, ¿es correcto su nombre?")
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
