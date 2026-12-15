"""«¿Qué le respondo?» (Héctor 15-dic 22:11).

Cuando quien llamó dejó un mensaje con preguntas ("¿ya está mi receta?", "¿a qué hora me atiende?"), la
secretaria le escribe al jefe: "Doctor, lo llamó la señora María del Carmen García a las 16:47: «…».
¿Qué le respondo cuando vuelva a llamar? Deme esa orden, por favor."

Lo que el jefe conteste (texto o voz) queda como RECADO para esa persona (se entrega por nombre y apellido,
como todos). Luego ella pregunta si se lo avisa ya:
- «llámala»: la secretaria la llama desde el número de la central ("Le llamo de parte del doctor…").
  Mostrar el número del doctor sería suplantarlo, y Android no deja que una app hable dentro de una llamada
  normal. Se descuenta como una llamada (~1 min estimado; la central registra lo real).
- «WhatsApp»: UN texto corto (plantilla de servicio, 40 s) desde el WhatsApp de la empresa, que termina
  con "para cualquier consulta comuníquese al teléfono o WhatsApp del doctor". Sin audio y sin conversación
  (Héctor 22:15): si ella llama al doctor, la secretaria le responde por teléfono.
- «no»: espera a que llame.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime

from . import minutos
from .aviso_voz import vocativo
from .llamada_simulada import senor_o_senora
from .modelos import Ficha, Recado

SEGUNDOS_PREGUNTA = 10          # el WhatsApp "¿qué le respondo?"
SEGUNDOS_DEVOLVER = 60          # estimado de la llamada de vuelta (la central registra lo real)
MAX_PENDIENTES = 10

_PREGUNTA = re.compile(
    r"\?|¿|\b(quiero saber|quisiera saber|quiere saber|pregunta|consulta|cu[aá]ndo|cu[aá]nto|d[oó]nde|"
    r"a qu[eé] hora|qu[eé] d[ií]a|puede|podr[ií]a|si ya|ya est[aá]|est[aá] list[oa]|me confirma|necesito saber)\b",
    re.I)


def _llano(t: str) -> str:
    t = unicodedata.normalize("NFD", (t or "").lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn").strip(" .!¡,")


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
    if not nombre or nombre == "usted" or not tiene_pregunta(mensaje) or not f.activa("recados"):
        return False
    f.por_responder = [x for x in f.por_responder if x.get("respuesta") == ""][-MAX_PENDIENTES + 1:]
    f.por_responder.append({"nombre": nombre, "numero": numero, "mensaje": mensaje[:300],
                            "fecha": ahora.isoformat(), "respuesta": ""})
    await lib.guardar_ficha(f)
    texto = (f"{vocativo(f)}, lo llamó {la_persona(nombre)} a las {ahora:%H:%M} y dejó este mensaje: «{mensaje}». "
             f"¿Qué le respondo cuando vuelva a llamar? Deme esa orden, por favor: escríbame o mándeme un audio.")
    from .resumen import SEGUNDOS_PLANTILLA_WHATSAPP, ventana_abierta
    extra = 0 if ventana_abierta(f, ahora) else SEGUNDOS_PLANTILLA_WHATSAPP
    await minutos.cobrar_lectura(lib, f, texto, ahora, "pregunta de su secretaria", SEGUNDOS_PREGUNTA + extra)
    await avisos.enviar("secretaria_que_respondo", {"cliente_id": f.cliente_id, "nombre": nombre, "numero": numero,
                                                    "texto": texto, "plantilla": bool(extra)})
    return True


def _decision(texto: str) -> str:
    t = _llano(texto)
    if re.match(r"(no|ahora no|cuando llame|espera|esperemos|nada)\b", t):
        return "esperar"
    if re.search(r"\bll[aá]m(a|ala|alo|ela|elo|e)\b|\bdevuelv|\bdevuel?ve", t):
        return "llamar"
    if re.search(r"whats|wasap|guasap|mensaje|escrib|mand(a|e)le|enviale|enviele|audio", t):
        return "whatsapp"
    if re.match(r"(si|claro|ok|dale|ya)\b", t):
        return "cual"
    return ""


async def responder(lib, avisos, f: Ficha, texto: str, ahora: datetime, libre: bool = True) -> dict | None:
    """El jefe contestó. Devuelve la respuesta de la secretaria, o None si esto no era para «¿qué le respondo?».
    libre=False: solo atiende «llámala / por WhatsApp / no» (el texto libre lo decide quien llama después)."""
    trato = vocativo(f)
    hecho = next((x for x in f.por_responder if x.get("respuesta")), None)
    if hecho:   # ya dio la respuesta: falta saber si se le avisa ya
        que = _decision(texto)
        if not que:
            return None
        if que == "cual":
            r = f"{trato}, ¿cómo le aviso a {la_persona(hecho['nombre'])}? Diga «llámala» o «por WhatsApp»."
            return {"respuesta": r, "voz": r}
        f.por_responder.remove(hecho)
        await lib.guardar_ficha(f)
        if que == "esperar":
            r = f"Entendido. Se lo diré cuando llame {la_persona(hecho['nombre'])}."
            return {"respuesta": r, "voz": r}
        if not hecho.get("numero"):
            r = f"{trato}, no tengo el número de {la_persona(hecho['nombre'])}. Se lo diré cuando vuelva a llamar."
            return {"respuesta": r, "voz": r}
        if que == "llamar":
            return await devolver_llamada(lib, avisos, f, hecho, ahora)
        return await avisar_por_whatsapp(lib, avisos, f, hecho, ahora)
    pendiente = next((x for x in f.por_responder if not x.get("respuesta")), None)
    if not pendiente or not libre:
        return None
    dicho = re.sub(r"(?i)^\s*((d[ií]gale|dile|resp[oó]ndale|cont[eé]stale|com[uú]n[ií]quele|av[ií]sele|av[ií]sale)"
                   r"(\s+(a\s+)?(ella|[eé]l))?\s+)?(que\s+)?", "", " ".join(texto.split())).strip()
    if len(dicho) < 3:
        return None
    dicho = dicho[:1].upper() + dicho[1:]
    # "…, que venga 20 minutos antes" → "… Por favor, venga 20 minutos antes" (así se le dice a ella)
    dicho = re.sub(r"(?i)[,.]?\s+y?\s*que\s+(venga|traiga|pase|recoja|llame|se apersone|ap[eé]rsonese|no olvide|"
                   r"confirme|est[eé])\b", lambda m: ". Por favor, " + m.group(1).lower(), dicho)
    rec = await lib.crear_recado(Recado(id="", cliente_id=f.cliente_id, para_nombre=pendiente["nombre"],
                                        texto=dicho[:500]))
    pendiente["respuesta"], pendiente["recado_id"] = dicho, rec.id
    await lib.guardar_ficha(f)
    r = (f"Listo, {vocativo(f, inicio=False)}. Cuando llame "
         f"{la_persona(pendiente['nombre'])} le diré: «{dicho}». ¿Quiere que se lo avise ya? Diga «llámala» "
         f"(la llamo de su parte), «por WhatsApp» (le mando un mensajito de texto) o «no» (espero a que llame).")
    await minutos.cobrar_lectura(lib, f, r, ahora, "lectura de sus órdenes")
    return {"respuesta": r, "voz": r, "botones": ["📞 Llámala", "💬 Por WhatsApp", "No, que llame"]}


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
    escrito = (f"{_saludo_hora(ahora)}. Le escribe la secretaria virtual {de_quien(f)}. {p['respuesta']}"
               + ("" if p["respuesta"].rstrip().endswith((".", "!", "?")) else ".")
               + f" Para cualquier consulta, comuníquese al teléfono o WhatsApp {de_quien(f)}"
               + (f": {numero}." if numero else "."))
    from .resumen import SEGUNDOS_PLANTILLA_WHATSAPP
    await minutos.cobrar_lectura(lib, f, escrito, ahora, f"WhatsApp a {p['nombre']} de su parte",
                                 SEGUNDOS_PLANTILLA_WHATSAPP)
    await avisos.enviar("secretaria_aviso_whatsapp", {
        "cliente_id": f.cliente_id, "numero": p["numero"], "nombre": p["nombre"], "texto": escrito,
        "recado_id": p.get("recado_id", ""), "plantilla": True, "no_responder": True})
    r = (f"Listo. Le escribí a {la_persona(p['nombre'])} por WhatsApp: «{escrito}» Si llama, le repito lo mismo "
         "por teléfono.")
    return {"respuesta": r, "voz": r}
