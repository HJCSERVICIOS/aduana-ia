"""«¿Qué le respondo?» (Héctor 15-dic 22:11).

Cuando quien llamó dejó un mensaje con preguntas ("¿ya está mi receta?", "¿a qué hora me atiende?"), la
secretaria le escribe al jefe: "Doctor, lo llamó la señora María del Carmen García a las 16:47: «…».
¿Qué le respondo cuando vuelva a llamar? Deme esa orden, por favor."

Lo que el jefe conteste (texto o voz) queda como RECADO para esa persona (se entrega por nombre y apellido,
como todos) y se le avisa AL TOQUE (Héctor 22:17), sin esperar a que vuelva a llamar. Si es una cita o
reunión sin lugar, antes pregunta la dirección (la del consultorio u oficina sale de la ficha).
- «Llámala y dile que…»: la secretaria la llama desde el número de la central ("Le llamo de parte del doctor…").
  Mostrar el número del doctor sería suplantarlo, y Android no deja que una app hable dentro de una llamada
  normal. Se descuenta como una llamada (~1 min estimado; la central registra lo real).
- Lo normal: UN texto corto (plantilla de servicio, 40 s) desde el WhatsApp de la empresa, que termina
  con "para cualquier consulta comuníquese al teléfono o WhatsApp del doctor". Sin audio y sin conversación
  (Héctor 22:15): si ella llama al doctor, la secretaria le responde por teléfono.
- «no»: espera a que llame.
"""
from __future__ import annotations

import os
import re
import unicodedata
from datetime import datetime, timedelta

from . import minutos
from .aviso_voz import vocativo
from .llamada_simulada import senor_o_senora
from .modelos import Ficha, Recado
from .tratamiento import a_quien

SEGUNDOS_PREGUNTA = 10          # el WhatsApp "¿qué le respondo?"
SEGUNDOS_DEVOLVER = 60          # estimado de la llamada de vuelta (la central registra lo real)
MAX_PENDIENTES = 10

_PREGUNTA = re.compile(
    r"\?|¿|\b(quiero saber|quisiera saber|quiere saber|pregunta|consulta|cu[aá]ndo|cu[aá]nto|d[oó]nde|"
    r"a qu[eé] hora|qu[eé] d[ií]a|puede|podr[ií]a|si ya|ya est[aá]|est[aá] list[oa]|me confirma|necesito saber|"
    r"te apuntas|se apunta|te animas|se anima|vienes|viene|vas a ir|va a ir|nos acompa[ñn]a[s]?)\b",
    re.I)


def _llano(t: str) -> str:
    t = unicodedata.normalize("NFD", (t or "").lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn").strip(" .!¡,")


# Héctor 22:45: no todo es trabajo. Un amigo que llama por la pichanga también recibe respuesta.
_PERSONAL = re.compile(r"(?i)\b(pichanga|fulbito|f[uú]tbol|partido|pelota|juerga|fiesta|cumplea[ñn]os|cumple|"
                       r"parrilla|chela|chelas|tomar unas|almuerzo familiar|reuni[oó]n familiar|tu (mam[aá]|pap[aá]|"
                       r"hermano|hermana|t[ií]o|t[ií]a)|compadre|comadre|causa|pata|primo|prima)\b")


def es_personal(mensaje: str) -> bool:
    return bool(_PERSONAL.search(mensaje or ""))


def tiene_pregunta(mensaje: str) -> bool:
    return bool(_PREGUNTA.search(mensaje or ""))


def la_persona(nombre: str) -> str:
    """'la señora María del Carmen García' / 'el señor Juan Ríos' / 'Alex Soto'."""
    t = senor_o_senora(nombre)
    return f"la señora {nombre}" if t == "señora" else f"el señor {nombre}" if t == "señor" else nombre


def de_quien(f: Ficha) -> str:
    """'del doctor Pedro Pérez' / 'de la señorita María Suárez' / 'de María Suárez'."""
    p = f.profesional or f.nombre
    return "del " + p[3:] if p.startswith("el ") else "de " + p


def _saludo_hora(ahora: datetime) -> str:
    return "Buenos días" if ahora.hour < 12 else "Buenas tardes" if ahora.hour < 19 else "Buenas noches"


async def anotar(lib, avisos, f: Ficha, nombre: str, numero: str, mensaje: str, ahora: datetime) -> bool:
    """Después de una llamada: si el mensaje trae preguntas, se las pasa al jefe. True si preguntó."""
    if not nombre or nombre == "usted" or not f.activa("recados"):
        return False
    from . import pagos_mes
    empresa = pagos_mes.empresa_de(f"{nombre} {mensaje}")
    if empresa:
        return await _anotar_empresa(lib, avisos, f, empresa, numero, mensaje, ahora)
    await acuse(lib, avisos, f, nombre, numero, ahora)
    if not tiene_pregunta(mensaje):
        oferta = ofrecer_recordatorio(f, mensaje, nombre)   # "los 12 la pensión de los chicos" → ¿le recuerdo el 11?
        if not oferta:
            return False
        await lib.guardar_ficha(f)
        texto = f"{vocativo(f)}, llamó {la_persona(nombre)} y dijo: «{mensaje}».{oferta}"
        await _mandar_pregunta(lib, avisos, f, nombre, numero, texto, ahora)
        return True
    f.por_responder = [x for x in f.por_responder if x.get("respuesta") == ""][-MAX_PENDIENTES + 1:]
    personal = es_personal(mensaje)
    f.por_responder.append({"nombre": nombre, "numero": numero, "mensaje": mensaje[:300],
                            "fecha": ahora.isoformat(), "respuesta": "", "personal": personal})
    await lib.guardar_ficha(f)
    if personal:
        texto = (f"{vocativo(f)}, lo llamó {nombre} por un asunto personal, a las {ahora:%H:%M}: «{mensaje}». "
                 "¿Qué le digo? Por ejemplo: «dile que sí», «dile que no» o «que me llame».")
    else:
        texto = (f"{vocativo(f)}, lo llamó {la_persona(nombre)} a las {ahora:%H:%M} y dejó este mensaje: «{mensaje}». "
                 f"¿Qué le respondo cuando vuelva a llamar? Deme esa orden, por favor: escríbame o mándeme un audio.")
    await _mandar_pregunta(lib, avisos, f, nombre, numero, texto, ahora)
    return True


async def acuse(lib, avisos, f: Ficha, nombre: str, numero: str, ahora: datetime) -> bool:
    """Función «responder al toque» (Héctor 23:34; apagada hasta que diga sí): a quien dejó un mensaje le llega
    al instante "recibí su mensaje y ya se lo pasé". Va escrito: el primer mensaje a un número que no nos
    escribió tiene que ser plantilla, y las plantillas no llevan audio. Se cobra como plantilla (40 s)."""
    if not numero or not f.activa("responder_al_toque") or not f.activa("enviar_mensajes"):
        return False
    from .resumen import SEGUNDOS_PLANTILLA_WHATSAPP
    texto = (f"{_saludo_hora(ahora)}, {la_persona(nombre)}. Le escribe la secretaria virtual {de_quien(f)}: recibí su "
             f"mensaje y ya se lo pasé {a_quien(f.profesional or f.nombre)}. Apenas me indique, le respondo.")
    await minutos.cobrar_lectura(lib, f, texto, ahora, f"WhatsApp a {nombre} (recibí su mensaje)",
                                 SEGUNDOS_PLANTILLA_WHATSAPP)
    await avisos.enviar("secretaria_aviso_whatsapp", {"cliente_id": f.cliente_id, "numero": numero, "nombre": nombre,
                                                      "texto": texto, "plantilla": True, "no_responder": True})
    return True


async def _mandar_pregunta(lib, avisos, f: Ficha, nombre: str, numero: str, texto: str, ahora: datetime):
    from .resumen import SEGUNDOS_PLANTILLA_WHATSAPP, ventana_abierta
    extra = 0 if ventana_abierta(f, ahora) else SEGUNDOS_PLANTILLA_WHATSAPP
    await minutos.cobrar_lectura(lib, f, texto, ahora, "pregunta de su secretaria", SEGUNDOS_PREGUNTA + extra)
    await avisos.enviar("secretaria_que_respondo", {"cliente_id": f.cliente_id, "nombre": nombre, "numero": numero,
                                                    "texto": texto, "plantilla": bool(extra),
                                                    # en la ventana va también como nota de voz: se prefiere oír
                                                    **({} if extra else {"voz": texto})})
    return True


async def _anotar_empresa(lib, avisos, f: Ficha, empresa: str, numero: str, mensaje: str, ahora: datetime) -> bool:
    """Héctor 22:49: bancos y seguros no se cortan; van al resumen. Si la misma empresa llama 3 veces en 30 días,
    se le pregunta qué decirles («córtales» o, por ejemplo, «que pago el 14 de cada mes»)."""
    from datetime import timedelta
    from . import pagos_mes
    if not f.activa(pagos_mes.rubro_empresa(empresa)) or empresa in f.respuestas_empresa or \
            any(x.get("empresa") and x["nombre"] == empresa for x in f.por_responder):
        return False
    veces = sum(1 for x in await lib.llamadas_desde(f.cliente_id, ahora - timedelta(days=30))
                if pagos_mes.empresa_de(f"{x.nombre} {x.detalle}") == empresa)
    if veces < pagos_mes.VECES_PARA_PREGUNTAR:
        return False
    tema = " por el tema de sus tarjetas de crédito" if re.search(r"(?i)tarjeta", mensaje) else f" («{mensaje}»)"
    f.por_responder.append({"nombre": empresa, "numero": numero, "mensaje": mensaje[:300], "fecha": ahora.isoformat(),
                            "respuesta": "", "empresa": True})
    await lib.guardar_ficha(f)
    texto = (f"{vocativo(f)}, he recibido {veces} llamadas de {empresa}{tema}. ¿Qué les digo cuando llamen? Por "
             "ejemplo: «córtales», o «que pago el 14 de cada mes».")
    await _mandar_pregunta(lib, avisos, f, empresa, numero, texto, ahora)
    return True


_LLAMALA = re.compile(r"(?i)^\s*ll[aá]m(ala|alo|ela|elo)\b[\s,]*(y\s+)?")
_CITA = re.compile(r"(?i)\b(cita|reuni[oó]n|consulta|visita|ap[eé]rs[oó]nese|apersone|venga|vengan|pase por)\b")
_LUGAR = re.compile(r"(?i)\b(av\.?|avenida|jr\.?|jir[oó]n|calle|ca\.|psje\.?|pasaje|mz\.?|manzana|lote|urb\.?|"
                    r"urbanizaci[oó]n|cuadra|n[uú]mero|n[°º]|piso|dpto|departamento|centro comercial|cc\.?|"
                    r"zoom|meet|virtual|por video|por tel[eé]fono)\b")
_EN_MI_SITIO = re.compile(r"(?i)\b(mi|el|la|nuestra?)\s+(oficina|consultorio|estudio|cl[ií]nica|local|empresa)\b")
_SIN_LUGAR = re.compile(r"(?i)^\s*(no hay|no tiene|sin direcci[oó]n|no hace falta|ninguna|da igual)\b")


def _lugar(f: Ficha, dicho: str) -> str | None:
    """Héctor 22:17: al confirmar una cita o reunión, SIEMPRE con dirección (quizá no conoce el sitio).
    '' = ya está o no hace falta; texto = dirección a agregar; None = hay que preguntarla."""
    if not _CITA.search(dicho) or _LUGAR.search(dicho):
        return ""
    if f.direccion and (_EN_MI_SITIO.search(dicho) or f.rubro not in ("ingeniero", "arquitecto", "empresario")):
        return f.direccion       # en su consultorio u oficina: la dirección de su ficha
    return None


def _de_que(dicho: str) -> str:
    return "la reunión" if re.search(r"(?i)reuni", dicho) else "la cita"


async def responder(lib, avisos, f: Ficha, texto: str, ahora: datetime, libre: bool = True) -> dict | None:
    """El jefe contestó. Devuelve la respuesta de la secretaria, o None si esto no era para «¿qué le respondo?».

    Héctor 22:17: en cuanto da la respuesta se le manda el WhatsApp a la persona (ya tenemos su número
    porque llamó): no se espera a que vuelva a llamar. «Llámala y dile que…» = la central la llama.
    libre=False: solo atiende la dirección que se le pidió (el texto libre puede ser otra orden)."""
    trato = vocativo(f)
    r = await _pagos(lib, f, texto, ahora)
    if r:
        return r
    if f.por_confirmar:
        r = await _confirmar(lib, avisos, f, texto, ahora)
        if r:
            return r
    esperando = next((x for x in f.por_responder if x.get("falta_direccion")), None)
    if esperando:
        from .whatsapp import interpretar as comando
        if comando(texto).tipo != "desconocida" or len(texto.strip()) < 3:
            return None
        lugar = "" if _SIN_LUGAR.search(texto) else " ".join(texto.split()).strip(" .")
        lugar = re.sub(r"(?i)^(es\s+|ser[aá]\s+|queda\s+)?(en\s+)?(la\s+(?=av|calle|cuadra|urb|manzana)|"
                       r"el\s+(?=jir|jr|pasaje|psje|centro|local))?", "", lugar)
        esperando.pop("falta_direccion")
        if lugar:
            esperando["respuesta"] += f" Dirección: {lugar[:1].upper() + lugar[1:]}."
        return await _avisar(lib, avisos, f, esperando, ahora)
    pendiente = next((x for x in f.por_responder if not x.get("respuesta")), None)
    if not pendiente or not libre:
        return None
    texto = " ".join(texto.split())
    llamar = bool(_LLAMALA.match(texto))
    dicho = re.sub(r"(?i)^\s*((d[ií]gale|dile|resp[oó]ndale|cont[eé]stale|com[uú]n[ií]quele|av[ií]sele|av[ií]sale)"
                   r"(\s+(a\s+)?(ella|[eé]l))?\s+)?(que\s+)?", "", _LLAMALA.sub("", texto)).strip()
    if len(dicho) < 3 and not re.match(r"(?i)^(s[ií]|no)[.!]*$", dicho):
        return None
    if pendiente.get("empresa"):
        f.por_responder = [x for x in f.por_responder if x is not pendiente]
        emp = pendiente["nombre"]
        if re.search(r"(?i)c[oó]rta|cuelga|no les respondas|no les digas nada|no contestes|b[oó]tal", dicho):
            f.respuestas_empresa[emp] = "córtales"
            r = f"Listo. Cuando llame {emp}, les digo que usted no atiende esa llamada y corto."
        else:
            dicho = dicho[:1].upper() + dicho[1:]
            f.respuestas_empresa[emp] = dicho
            r = f"Listo. Cuando llame {emp}, les diré: «{dicho}»." + ofrecer_recordatorio(
                f, f"{dicho} {pendiente['mensaje']}", emp)
        await lib.guardar_ficha(f)
        await minutos.cobrar_lectura(lib, f, r, ahora, "lectura de sus órdenes")
        return {"respuesta": r, "voz": r}
    if re.match(r"(?i)^(que\s+)?(me\s+llame|llame|me\s+devuelva|p[aá]same\s+su\s+llamada|pasa(me|la)\b)", dicho):
        # "dile que me llame": se le avisa y su próxima llamada pasa directo, sin secretaria (hasta mañana)
        from datetime import timedelta
        f.pase_directo.append({"nombre": pendiente["nombre"], "numero": pendiente.get("numero", ""),
                               "hasta": (ahora + timedelta(days=1)).date().isoformat()})
        el = "Ella" if f.genero == "f" else "Él"
        dicho = f"{el} le pide que lo llame." if f.genero != "f" else f"{el} le pide que la llame."
        pendiente["pase"] = True
    elif re.match(r"(?i)^s[ií][.!]*$", dicho):
        dicho = "Dice que sí."
    elif re.match(r"(?i)^no[.!]*$", dicho):
        dicho = "Dice que no."
    dicho = dicho[:1].upper() + dicho[1:]
    # "…, que venga 20 minutos antes" → "… Por favor, venga 20 minutos antes" (así se le dice a ella)
    dicho = re.sub(r"(?i)[,.]?\s+y?\s*que\s+(venga|traiga|pase|recoja|llame|se apersone|ap[eé]rsonese|no olvide|"
                   r"confirme|est[eé])\b", lambda m: ". Por favor, " + m.group(1).lower(), dicho)
    dicho = dicho.rstrip() + ("" if dicho.rstrip().endswith((".", "!", "?")) else ".")
    pendiente["respuesta"], pendiente["llamar"] = dicho, llamar
    pendiente["oferta_pago"] = ofrecer_recordatorio(f, f"{dicho} {pendiente['mensaje']}", pendiente["nombre"])
    lugar = _lugar(f, dicho)
    if lugar:
        pendiente["respuesta"] += f" Dirección: {lugar}."
    if lugar is None:
        pendiente["falta_direccion"] = True
        await lib.guardar_ficha(f)
        r = f"{trato}, por favor, indíqueme la dirección donde será {_de_que(dicho)}."
        await minutos.cobrar_lectura(lib, f, r, ahora, "pregunta de su secretaria")
        return {"respuesta": r, "voz": r}
    return await _avisar(lib, avisos, f, pendiente, ahora)


async def _avisar(lib, avisos, f: Ficha, p: dict, ahora: datetime) -> dict:
    """Queda como recado (si vuelve a llamar se lo repite) y se le avisa ya: WhatsApp o llamada."""
    rec = await lib.crear_recado(Recado(id="", cliente_id=f.cliente_id, para_nombre=p["nombre"],
                                        texto=p["respuesta"][:500]))
    p["recado_id"] = rec.id
    f.por_responder = [x for x in f.por_responder if x is not p]
    await lib.guardar_ficha(f)
    pase = (f" Si {la_persona(p['nombre'])} llama, le paso la llamada directo." if p.get("pase") else "")
    if not f.activa("enviar_mensajes"):
        r = (f"Listo, {vocativo(f, inicio=False)}. Cuando vuelva a llamar {la_persona(p['nombre'])} le diré "
             f"«{p['respuesta']}» (la función de enviarle mensajes está apagada).{pase}")
        await minutos.cobrar_lectura(lib, f, r, ahora, "lectura de sus órdenes")
        return {"respuesta": r, "voz": r}
    if not p.get("numero"):
        r = (f"Listo, {vocativo(f, inicio=False)}. No tengo el número de {la_persona(p['nombre'])}: "
             f"cuando vuelva a llamar le diré «{p['respuesta']}»")
        await minutos.cobrar_lectura(lib, f, r, ahora, "lectura de sus órdenes")
        return {"respuesta": r, "voz": r}
    if p.get("llamar"):
        r = await devolver_llamada(lib, avisos, f, p, ahora)
    else:
        r = await avisar_por_whatsapp(lib, avisos, f, p, ahora)
    extra = pase + p.get("oferta_pago", "")
    if extra:
        r = {**r, "respuesta": r["respuesta"] + extra, "voz": r["voz"] + extra}
    return r


async def devolver_llamada(lib, avisos, f: Ficha, p: dict, ahora: datetime) -> dict:
    dice = (f"{_saludo_hora(ahora)}, {la_persona(p['nombre'])}. Le llamo de parte {de_quien(f)}. "
            f"Me indicó que le comunique: {p['respuesta']}")
    await minutos.cobrar_lectura(lib, f, dice, ahora, f"llamé a {p['nombre']} de su parte", SEGUNDOS_DEVOLVER)
    await avisos.enviar("secretaria_devolver_llamada", {
        "cliente_id": f.cliente_id, "numero": p["numero"], "nombre": p["nombre"], "dice": dice,
        "recado_id": p.get("recado_id", "")})
    r = f"Ahora mismo llamo a {la_persona(p['nombre'])} desde la central y le digo: «{dice}»"
    return {"respuesta": r, "voz": r}


def _numero_publico(f: Ficha) -> str:
    n = "".join(c for c in (f.movil or "") if c.isdigit())[-9:]
    return f"{n[:3]} {n[3:6]} {n[6:]}" if len(n) == 9 else n


async def avisar_por_whatsapp(lib, avisos, f: Ficha, p: dict, ahora: datetime) -> dict:
    """Héctor 15-dic 22:15: UN solo texto corto desde el WhatsApp de la empresa. Sin audio, sin «responda sí»
    y no se le vuelve a contestar por ahí: si tiene dudas, llama o escribe al número del profesional y la
    secretaria le responde por teléfono con lo ordenado (el recado sigue anotado)."""
    numero = _numero_publico(f)
    escrito = f"{_saludo_hora(ahora)}. Le escribe la secretaria virtual {de_quien(f)}. {p['respuesta']}"
    if not p.get("personal"):   # a un amigo no se le da "para consultas…": ya tiene su número
        escrito += f" Para cualquier consulta, comuníquese al teléfono o WhatsApp {de_quien(f)}" + (
            f": {numero}." if numero else ".")
    from .resumen import SEGUNDOS_PLANTILLA_WHATSAPP
    await minutos.cobrar_lectura(lib, f, escrito, ahora, f"WhatsApp a {p['nombre']} de su parte",
                                 SEGUNDOS_PLANTILLA_WHATSAPP)
    await avisos.enviar("secretaria_aviso_whatsapp", {
        "cliente_id": f.cliente_id, "numero": p["numero"], "nombre": p["nombre"], "texto": escrito,
        "recado_id": p.get("recado_id", ""), "plantilla": True, "no_responder": True})
    r = (f"Listo, {vocativo(f, inicio=False)}. Ya le escribí a {la_persona(p['nombre'])} por WhatsApp: «{escrito}» "
         "Si vuelve a llamar, le repito lo mismo.")
    return {"respuesta": r, "voz": r}


# ---------------- citas y reuniones que hay que consultar (Héctor 15-dic 22:20) ----------------

async def pedir_cita(lib, avisos, f: Ficha, nombre: str, numero: str, inicio: datetime, motivo: str,
                     ahora: datetime) -> tuple[object | None, str]:
    """Alguien pide cita o reunión. Se reserva la hora. Si el jefe dijo «agéndalas sola», queda confirmada;
    si no, se le consulta (hora, lugar y motivo) y a quien llamó se le avisa por WhatsApp cuando la apruebe.
    Devuelve (cita o None si la hora no está libre, lo que se le dice a quien llama)."""
    from . import agenda
    from .modelos import una_cita
    cita = await agenda.reservar(lib, f, inicio, nombre, numero, motivo, ahora, por_confirmar=f.agendar != "sola")
    if not cita:
        return None, "Esa hora ya no está libre. ¿Le busco otra?"
    cuando = agenda.decir_hora(cita.inicio)
    if f.agendar == "sola":
        await avisos.enviar("secretaria_cita", {"cliente_id": f.cliente_id, "inicio": cita.inicio.isoformat(),
                                                "nombre": nombre, "celular": numero, "motivo": motivo})
        return cita, f"Listo, queda agendada para el {cuando}."
    p = {"cita_id": cita.id, "nombre": nombre, "numero": numero, "inicio": cita.inicio.isoformat(),
         "motivo": motivo, "fecha": ahora.isoformat()}
    f.por_confirmar = f.por_confirmar[-MAX_PENDIENTES + 1:] + [p]
    await lib.guardar_ficha(f)
    await _preguntar_cita(lib, avisos, f, p, ahora)
    return cita, (f"Le separo {una_cita(f)} para el {cuando}. Se la consulto {a_quien(f.profesional or f.nombre)} y apenas me la confirme "
                  "le aviso por WhatsApp.")


def _texto_cita(f: Ficha, p: dict, insistiendo: bool = False) -> str:
    from . import agenda
    from .modelos import una_cita
    inicio = datetime.fromisoformat(p["inicio"])
    llamo = datetime.fromisoformat(p["fecha"])
    motivo = f" Motivo: {p['motivo']}." if p.get("motivo") else ""
    if insistiendo:
        dia = "hoy" if llamo.date() == datetime.now(llamo.tzinfo).date() else f"el {agenda.DIAS_ES[llamo.weekday()]}"
        return (f"{vocativo(f)}, {dia} llamó {la_persona(p['nombre'])} y pidió {una_cita(f)} para el "
                f"{agenda.decir_hora(inicio)}.{motivo} ¿Puede confirmármela, por favor, para yo poderle responder?")
    return (f"{vocativo(f)}, llamó {la_persona(p['nombre'])} y pidió {una_cita(f)} para el "
            f"{agenda.decir_hora(inicio)}.{motivo} ¿Se la confirmo?")


async def _preguntar_cita(lib, avisos, f: Ficha, p: dict, ahora: datetime, insistiendo: bool = False):
    from .resumen import SEGUNDOS_PLANTILLA_WHATSAPP, ventana_abierta
    texto = _texto_cita(f, p, insistiendo)
    extra = 0 if ventana_abierta(f, ahora) else SEGUNDOS_PLANTILLA_WHATSAPP
    await minutos.cobrar_lectura(lib, f, texto, ahora, "pregunta de su secretaria", SEGUNDOS_PREGUNTA + extra)
    await avisos.enviar("secretaria_confirmar_cita", {
        "cliente_id": f.cliente_id, "texto": texto, "plantilla": bool(extra), "cita_id": p["cita_id"],
        "botones": ["✅ Confírmela", "❌ No"], **({} if extra else {"voz": texto})})


# «Si llama Rosa, dile…» es otra orden, no un «sí» a la cita que se le consultó.
_SI_CITA = re.compile(r"^(si\b(?! (\w+ ){0,5}(llaman?|vienen?|preguntan?|escriben?)\b)|confirm|ok|dale|claro|ya|correcto|perfecto|esta bien|de acuerdo)")
_NO_CITA = re.compile(r"^(no|cancel|anul|otra hora|otro dia|cambia)")


async def _confirmar(lib, avisos, f: Ficha, texto: str, ahora: datetime) -> dict | None:
    from .modelos import una_cita
    t = _llano(re.sub(r"^[^\w¡¿]+", "", texto))
    p = f.por_confirmar[0]
    if _SI_CITA.match(t):
        f.por_confirmar.pop(0)
        from . import agenda
        await _google_confirmada(lib, f, p)
        cual = una_cita(f).split()[1]
        inicio = datetime.fromisoformat(p["inicio"])
        dicho = f"Su {cual} del {agenda.decir_hora(inicio)} está confirmada."
        e = {"nombre": p["nombre"], "numero": p["numero"], "mensaje": "pidió " + una_cita(f),
             "fecha": p["fecha"], "respuesta": dicho, "llamar": False}
        lugar = _lugar(f, dicho)
        if lugar:
            e["respuesta"] += f" Dirección: {lugar}."
        if lugar is None:
            e["falta_direccion"] = True
            f.por_responder.append(e)
            await lib.guardar_ficha(f)
            r = f"{vocativo(f)}, por favor, indíqueme la dirección donde será {_de_que(dicho)}."
            await minutos.cobrar_lectura(lib, f, r, ahora, "pregunta de su secretaria")
            return {"respuesta": r, "voz": r}
        await lib.guardar_ficha(f)
        return await _avisar(lib, avisos, f, e, ahora)
    if _NO_CITA.match(t):
        f.por_confirmar.pop(0)
        await lib.borrar_cita(f.cliente_id, p["cita_id"])
        from . import google_calendar
        await google_calendar.quitar_cita(f, p["cita_id"])
        f.por_responder.append({"nombre": p["nombre"], "numero": p["numero"], "mensaje": "pidió " + una_cita(f),
                                "fecha": p["fecha"], "respuesta": ""})
        await lib.guardar_ficha(f)
        r = (f"Entendido, la cancelo. ¿Qué le digo a {la_persona(p['nombre'])}? Por ejemplo: «que venga el viernes "
             "a las 5» o «que llame la próxima semana».")
        await minutos.cobrar_lectura(lib, f, r, ahora, "pregunta de su secretaria")
        return {"respuesta": r, "voz": r}
    return None


async def _google_confirmada(lib, f: Ficha, p: dict):
    """Confirmada: en su Google Calendar se quita el «(por confirmar)»."""
    from . import google_calendar
    if not google_calendar.conectado(f):
        return
    inicio = datetime.fromisoformat(p["inicio"])
    cita = next((c for c in await lib.citas_entre(f.cliente_id, inicio, inicio + timedelta(minutes=1))
                 if str(c.id) == str(p["cita_id"])), None)
    if cita:
        await google_calendar.poner_cita(f, cita, por_confirmar=False)


# Héctor 22:26: "súper pendiente": con la ventana abierta, cada hora y media le pregunta cómo va.
CADA_MIN = int(os.getenv("SECRETARIA_SEGUIMIENTO_MIN", "90"))
# Lo que descuenta cada «¿cómo vamos?» (decidido por Héctor: 10 s cada uno; «todo se cobra»).
SEGUNDOS_SEGUIMIENTO = int(os.getenv("SECRETARIA_SEGUNDOS_SEGUIMIENTO", "10"))   # Héctor 15-dic 23:05: 10 s
BOTONES_SEGUIMIENTO = ["🎙️ Dar órdenes", "👍 Todo bien"]


def frase_seguimiento(f: Ficha) -> str:
    return f"{vocativo(f)}, disculpe que lo interrumpa. ¿Cómo vamos? ¿Tiene nuevas órdenes para mí?"


async def insistir(lib, avisos, f: Ficha, ahora: datetime, cada_min: int | None = None) -> bool:
    """Héctor 22:20 y 22:26: no dejarlo abandonado. SOLO con la ventana de WhatsApp abierta (él nos escribió
    en las últimas 24 h; nunca iniciamos nosotros), de 8 am a 8 pm, cada hora y media le habla por NOTA DE VOZ:
    si hay algo pendiente (cita por confirmar, «¿qué le respondo?») se lo pregunta; si no, «¿cómo vamos?».
    No lo interrumpe si nos escribió o le hablamos hace menos de hora y media, ni si ese día dijo «no»."""
    from .resumen import ventana_abierta
    from datetime import timedelta
    cada = timedelta(minutes=cada_min or CADA_MIN)
    if not (8 <= ahora.hour < 20) or not f.configurada or not ventana_abierta(f, ahora):
        return False
    for marca in (f.ultimo_insistir, f.ultimo_mensaje):
        if marca and ahora - datetime.fromisoformat(marca) < cada:
            return False
    if f.ordenes_no == ahora.date().isoformat() or (await minutos.saldo(lib, f, ahora)).agotado:
        return False
    if any(ahora - x.hora < cada and (x.accion == "jefe" or (x.detalle or "").startswith(
            ("lectura de sus órdenes", "pregunta de su secretaria", "tarjeta")))
           for x in await lib.llamadas_desde(f.cliente_id, ahora - cada)):
        return False
    antiguos = lambda x: ahora - datetime.fromisoformat(x["fecha"]) >= timedelta(hours=1)  # noqa: E731
    cita = next((x for x in f.por_confirmar if antiguos(x)), None)
    pregunta = next((x for x in f.por_responder if not x.get("respuesta") and antiguos(x)), None)
    f.ultimo_insistir = ahora.isoformat()
    await lib.guardar_ficha(f)
    if cita:
        await _preguntar_cita(lib, avisos, f, cita, ahora, insistiendo=True)
        return True
    if pregunta:
        texto = (f"{vocativo(f)}, {la_persona(pregunta['nombre'])} sigue esperando su respuesta: "
                 f"«{pregunta['mensaje']}». ¿Qué le respondo, por favor?")
        await minutos.cobrar_lectura(lib, f, texto, ahora, "pregunta de su secretaria", SEGUNDOS_PREGUNTA)
        await avisos.enviar("secretaria_que_respondo", {"cliente_id": f.cliente_id, "nombre": pregunta["nombre"],
                                                        "numero": pregunta["numero"], "texto": texto, "voz": texto})
        return True
    texto = frase_seguimiento(f)
    if f.activa("cumpleanos") and f.pidio_cumple != ahora.date().isoformat():
        from . import cumpleanos
        extra = cumpleanos.pedido(f)
        if extra:
            texto += extra
            f.pidio_cumple = ahora.date().isoformat()
            await lib.guardar_ficha(f)
    if SEGUNDOS_SEGUIMIENTO:
        await minutos.cobrar_lectura(lib, f, texto, ahora, "seguimiento «¿cómo vamos?»", SEGUNDOS_SEGUIMIENTO)
    await avisos.enviar("secretaria_seguimiento", {"cliente_id": f.cliente_id, "texto": texto, "voz": texto,
                                                   "botones": BOTONES_SEGUIMIENTO})
    return True


# ---------------- pagos de cada mes y empresas (Héctor 22:49–22:51) ----------------

async def _pagos(lib, f: Ficha, texto: str, ahora: datetime) -> dict | None:
    from . import configuracion, pagos_mes
    t = _llano(re.sub(r"^[^\w¡¿]+", "", texto))
    if f.ofrecer_pago:
        o = f.ofrecer_pago
        if re.match(r"^(si|claro|ok|dale|ya|por favor|hazme recordar|recuerdame|perfecto)", t):
            f.ofrecer_pago = {}
            hecho = configuracion.anotar_pago(f, o["dia"], o["texto"], solo=True)
            await lib.guardar_ficha(f)
            r = f"Listo, {vocativo(f, inicio=False)}. {hecho[2:]}."
            await minutos.cobrar_lectura(lib, f, r, ahora, "lectura de sus órdenes")
            return {"respuesta": r, "voz": r}
        if re.match(r"^(no|no gracias|ahora no|nada)\b", t):
            f.ofrecer_pago = {}
            await lib.guardar_ficha(f)
            r = "Entendido, no se lo recuerdo."
            return {"respuesta": r, "voz": r}
    from . import cumpleanos
    cumple = cumpleanos.leer(texto)
    if cumple:
        hecho = cumpleanos.anotar(f, *cumple)
        await lib.guardar_ficha(f)
        r = f"Listo, {vocativo(f, inicio=False)}. {hecho[2:]}."
        await minutos.cobrar_lectura(lib, f, r, ahora, "lectura de sus órdenes")
        return {"respuesta": r, "voz": r}
    from . import recordatorios as rec
    hecho = rec.responder_bloque(f, texto)        # respuesta a la pregunta de la mañana (de a pocos)
    if hecho:
        await lib.guardar_ficha(f)
        await minutos.cobrar_lectura(lib, f, hecho, ahora, "lectura de sus órdenes")
        return {"respuesta": hecho, "voz": hecho}
    orden = pagos_mes.leer_orden(texto)
    if orden:
        hecho = configuracion.anotar_pago(f, orden[0], orden[1], solo=True)
    else:
        hecho = rec.completar_fecha(f, texto) or pagos_mes.completar_fecha(f, texto)
    if not hecho:
        return None
    await lib.guardar_ficha(f)
    r = f"Listo, {vocativo(f, inicio=False)}. {hecho[2:]}."
    await minutos.cobrar_lectura(lib, f, r, ahora, "lectura de sus órdenes")
    return {"respuesta": r, "voz": r}


def ofrecer_recordatorio(f: Ficha, texto: str, quien: str = "") -> str:
    """Si en la respuesta o el mensaje hay un pago con día, ofrece recordárselo cada mes el día antes."""
    from . import pagos_mes
    dia = pagos_mes.dia_de_pago(texto)
    if not dia or not f.activa("pagos"):
        return ""
    aviso = dia - 1 if dia > 1 else dia
    que = pagos_mes.concepto(texto, quien)
    hacer = ("pasar " if que.startswith("la pensión") else "pagar ") + que
    f.ofrecer_pago = {"dia": aviso, "texto": hacer}
    return f" ¿Desea que le recuerde el día {aviso} de cada mes que tiene que {hacer}, para que no se le olvide?"
