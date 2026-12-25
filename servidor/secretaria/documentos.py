"""Leer las fotos de documentos que el jefe manda por WhatsApp (Héctor 19-dic-2026, 12:22).

El profesional le manda a su secretaria la foto de una receta, una factura o recibo, o una citación, y ella
la anota. Solo si aceptó la función en la configuración ("Activo la función para leer las fotos…, ¿está de
acuerdo?"); viene apagada.

Cómo va:
  1. n8n manda la foto a /secretaria/documento con el celular que la envió.
  2. Se lee (ver LECTOR): o la foto va directo a Gemini Flash-Lite, o PaddleOCR saca el texto aquí en el
     servidor y Gemini solo ordena ese texto. Las dos devuelven el mismo `Documento`.
  3. Ella NO guarda nada todavía: le contesta lo que entendió y pregunta «¿Está bien?».
  4. «sí» → se anota con las mismas órdenes de siempre (ordenes.aplicar):
       factura/recibo → recordatorio UN DÍA ANTES del vencimiento (y «todos los meses» = pago mensual);
       citación/cita  → "ir" con día, hora y dirección (si falta la dirección, la pide);
       receta         → nota con los medicamentos (sin consejos médicos) y, si trae control, el control;
       otra cosa      → nota en su agenda de hoy.
     Cualquier otra respuesta es una corrección ("el monto es 150", "es en Av. Arequipa 123").
  5. Se descuentan 10 s por foto leída (como el «¿cómo vamos?»).

Privacidad (Ley 29733; las recetas son datos de salud, sensibles):
  - La foto solo vive en memoria mientras se lee; nunca se escribe en disco ni en los registros.
  - Lo que espera su «sí» vive en memoria (se pierde si el servidor reinicia) y vence en 24 h.
  - En el calendario .ics (que lee Google) una receta sale como "💊 Medicamentos (detalle en su WhatsApp)".
  - Con Gemini, usar la API de pago: Google no usa esos datos para entrenar (la gratuita sí).
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import time as _reloj
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta

from loguru import logger

from .modelos import Ficha

# "gemini" = la foto va directo a Gemini Flash-Lite (recomendado tras medir: ver LEEME).
# "paddle" = PaddleOCR saca el texto aquí y Gemini solo lo ordena (la foto no sale del servidor).
LECTOR = os.getenv("SECRETARIA_LECTOR_FOTOS", "gemini").strip().lower()
SEGUNDOS_POR_FOTO = 10
VIGENCIA = timedelta(hours=24)
MAX_IMAGEN = 8 * 1024 * 1024        # WhatsApp comprime las fotos a < 1 MB; 8 MB por si mandan un documento
MAX_PIXELES = 50_000_000
TIPOS_IMAGEN = ("image/jpeg", "image/png", "image/webp")
HABILIDAD = "leer_documentos"
MARCA_SALUD = "💊"


@dataclass
class Documento:
    tipo: str = "otro"            # factura | citacion | receta | yape | otro
    emisor: str = ""              # "Luz del Sur", "Juzgado de Paz de Surco", "Dr. Ramos"
    asunto: str = ""              # "recibo de luz", "audiencia de conciliación"
    monto: float = 0.0
    vence: str = ""               # AAAA-MM-DD (facturas)
    fecha: str = ""               # AAAA-MM-DD (citación o control médico)
    hora: str = ""                # HH:MM
    lugar: str = ""
    medicamentos: list[dict] = field(default_factory=list)   # [{"nombre", "dosis", "frecuencia", "duracion"}]
    resumen: str = ""             # una línea, para "otro"
    mensual: bool = False         # «todos los meses»: también va a sus pagos de cada mes

    @classmethod
    def de_dict(cls, d: dict) -> "Documento":
        doc = cls()
        for k in ("tipo", "emisor", "asunto", "vence", "fecha", "hora", "lugar", "resumen"):
            setattr(doc, k, " ".join(str(d.get(k) or "").split())[:200])
        try:
            doc.monto = round(float(str(d.get("monto") or 0).replace(",", ".")), 2)
        except ValueError:
            doc.monto = 0.0
        doc.medicamentos = [{k: " ".join(str(m.get(k) or "").split())[:80]
                             for k in ("nombre", "dosis", "frecuencia", "duracion")}
                            for m in (d.get("medicamentos") or []) if isinstance(m, dict) and m.get("nombre")][:10]
        doc.tipo = doc.tipo.lower() if doc.tipo.lower() in ("factura", "citacion", "receta", "yape") else "otro"
        doc.vence, doc.fecha = _iso(doc.vence), _iso(doc.fecha)
        doc.hora = _hhmm(doc.hora)
        return doc


def _iso(t: str) -> str:
    try:
        return date.fromisoformat(t[:10]).isoformat()
    except ValueError:
        return ""


def _hhmm(t: str) -> str:
    m = re.match(r"^(\d{1,2})[:.h](\d{2})", t or "")
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m and int(m.group(1)) < 24 and int(m.group(2)) < 60 else ""


# ---------- leer ----------

ESQUEMA = {"type": "OBJECT", "properties": {
    "tipo": {"type": "STRING", "enum": ["factura", "citacion", "receta", "yape", "otro"]},
    "emisor": {"type": "STRING"}, "asunto": {"type": "STRING"}, "monto": {"type": "NUMBER"},
    "vence": {"type": "STRING"}, "fecha": {"type": "STRING"}, "hora": {"type": "STRING"},
    "lugar": {"type": "STRING"}, "resumen": {"type": "STRING"},
    "medicamentos": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
        "nombre": {"type": "STRING"}, "dosis": {"type": "STRING"}, "frecuencia": {"type": "STRING"},
        "duracion": {"type": "STRING"}}}}},
    "required": ["tipo"]}


def instruccion(hoy: date) -> str:
    return (f"Hoy es {hoy.isoformat()} (Perú). Es un documento que un profesional le mandó a su secretaria. "
            "Devuelve JSON. tipo: 'factura' (factura, boleta, recibo de luz/agua/teléfono/internet, estado de "
            "cuenta: algo que hay que pagar), 'citacion' (citación, notificación judicial o fiscal, cita, "
            "invitación con día y hora: un lugar al que hay que ir), 'receta' (receta médica), 'yape' (captura de "
            "un pago por Yape o Plin) u 'otro'. emisor: quién lo emite (empresa, juzgado, médico). asunto: de qué "
            "trata, en pocas palabras. monto: total a pagar en soles. vence: fecha de vencimiento AAAA-MM-DD. "
            "fecha y hora: cuándo hay que ir (o el próximo control de la receta), AAAA-MM-DD y HH:MM de 24 h. "
            "lugar: dirección donde hay que ir. medicamentos: cada uno con nombre, dosis, frecuencia y duración, "
            "tal como están escritos. resumen: una línea con lo importante (solo para 'otro'). Si un dato no "
            "aparece o no se lee con seguridad, déjalo vacío: NO inventes nada.")


async def _gemini(api_key: str, modelo: str, contenido: list, hoy: date) -> dict:
    from google import genai
    from google.genai import types

    cliente = genai.Client(api_key=api_key)
    from .voz import generar
    r = await generar(cliente,
        model=modelo, contents=contenido,
        config=types.GenerateContentConfig(system_instruction=instruccion(hoy), response_mime_type="application/json",
                                           response_schema=ESQUEMA, temperature=0))
    try:
        return json.loads(r.text or "{}")
    except json.JSONDecodeError:
        logger.warning("Secretaria: Gemini no devolvió JSON al leer un documento")   # sin el contenido (privacidad)
        return {}


async def leer_con_gemini(api_key: str, imagen: bytes, mime: str, modelo: str, hoy: date) -> Documento | None:
    """La foto tal cual a Gemini Flash-Lite: lee mejor la letra a mano y no instala nada."""
    from google.genai import types
    d = await _gemini(api_key, modelo, [types.Part.from_bytes(data=imagen, mime_type=mime)], hoy)
    return Documento.de_dict(d) if d else None


_paddle = None


def _ocr():
    """PaddleOCR (Apache 2.0) con los modelos livianos PP-OCRv5 mobile: se carga una sola vez (~2 s)."""
    global _paddle
    if _paddle is None:
        from paddleocr import PaddleOCR
        _paddle = PaddleOCR(lang="es", text_detection_model_name="PP-OCRv5_mobile_det",
                            text_recognition_model_name="latin_PP-OCRv5_mobile_rec",
                            use_doc_orientation_classify=False, use_doc_unwarping=False,
                            use_textline_orientation=False,
                            enable_mkldnn=os.getenv("SECRETARIA_OCR_MKLDNN", "0") == "1",   # paddle 3.3: oneDNN falla
                            cpu_threads=int(os.getenv("SECRETARIA_OCR_HILOS", "2")))
    return _paddle


def texto_de_imagen(imagen: bytes, lado_max: int = 1600) -> str:
    """PaddleOCR sobre la foto, en memoria (no toca el disco). Devuelve las líneas leídas, en orden."""
    import numpy as np
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(imagen)) as im:
        if im.width * im.height > MAX_PIXELES:   # «bomba»: archivo chico que al abrirse llena la memoria
            return ""
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((lado_max, lado_max))
        arr = np.asarray(im)[:, :, ::-1].copy()      # PaddleOCR espera BGR
    lineas: list[str] = []
    for res in _ocr().predict(arr):
        lineas += [t for t in (res.get("rec_texts") or []) if t and t.strip()]
    return "\n".join(lineas)


async def leer_con_paddle(api_key: str, imagen: bytes, modelo: str, hoy: date) -> Documento | None:
    """PaddleOCR aquí (la foto no sale del servidor) y Gemini solo ordena el TEXTO."""
    texto = await asyncio.to_thread(texto_de_imagen, imagen)
    if not texto.strip():
        return None
    d = await _gemini(api_key, modelo, ["Texto leído por OCR del documento:\n" + texto[:6000]], hoy)
    return Documento.de_dict(d) if d else None


async def leer(api_key: str, imagen: bytes, mime: str, modelo: str, hoy: date, lector: str = "") -> Documento | None:
    lector = lector or LECTOR
    t0 = _reloj.perf_counter()
    try:
        if lector == "paddle":
            doc = await leer_con_paddle(api_key, imagen, modelo, hoy)
        else:
            doc = await leer_con_gemini(api_key, imagen, mime, modelo, hoy)
    finally:
        del imagen   # solo en memoria; el que llama también suelta su copia
    logger.info(f"Secretaria: documento leído con {lector} en {_reloj.perf_counter() - t0:.1f} s"
                f" → {doc.tipo if doc else 'nada'}")   # el tipo, nunca el contenido
    return doc


# ---------- lo que ella contesta ----------

def _dia(iso: str) -> str:
    from .agenda import decir_dia
    return decir_dia(date.fromisoformat(iso))


def _may(t: str) -> str:
    return t[:1].upper() + t[1:]


def _que_es(doc: Documento) -> str:
    return " de ".join(x for x in (doc.asunto, doc.emisor) if x) or "documento"


def recordar_el(doc: Documento, hoy: date) -> date | None:
    """Factura: un día antes de que venza (Héctor 15-dic: pagos «UN DÍA ANTES»); si ya es mañana, hoy."""
    if not doc.vence:
        return None
    v = date.fromisoformat(doc.vence)
    return max(v - timedelta(days=1), hoy) if v >= hoy else None


def lo_que_falta(doc: Documento, hoy: date) -> str:
    """La pregunta que ella hace si falta algo para anotarlo (o '')."""
    if doc.tipo == "factura" and not doc.vence:
        return "¿Para qué fecha es el pago?"
    if doc.tipo == "citacion" and not doc.fecha:
        return "¿Qué día es?"
    if doc.tipo == "citacion" and not doc.lugar:
        return "¿En qué dirección es?"
    return ""


def propuesta(doc: Documento, hoy: date) -> str:
    """'Anoté esto de su foto: … ¿Está bien?' (aún no se guarda nada)."""
    from .minutos import soles
    lineas: list[str] = []
    if doc.tipo == "factura":
        l = f"🧾 {_may(_que_es(doc))}"
        l += f": {soles(doc.monto)}" if doc.monto else ""
        if doc.vence:
            v = date.fromisoformat(doc.vence)
            if v < hoy:
                l += f", venció el {_dia(doc.vence)}. ⚠️ Ya está vencido: se lo dejo para hoy."
            else:
                r = recordar_el(doc, hoy)
                l += f", vence el {_dia(doc.vence)}. Se lo recuerdo " + (
                    "hoy." if r == hoy else f"el {_dia(r.isoformat())}, un día antes.")
        if doc.mensual:
            l += " Y todos los meses."
        lineas.append(l)
    elif doc.tipo == "citacion":
        l = f"📄 {_may(_que_es(doc))}"
        if doc.fecha:
            l += f": el {_dia(doc.fecha)}"
            if doc.hora:
                from .agenda import a_las
                l += " " + a_las(datetime.fromisoformat(f"{doc.fecha}T{doc.hora}"))
        if doc.lugar:
            l += f", en {doc.lugar}"
        l += ". Lo pongo en su agenda y le aviso una hora antes." if doc.fecha and doc.hora else \
            (". Lo pongo en su agenda." if doc.fecha else ".")
        lineas.append(l)
    elif doc.tipo == "receta":
        quien = f" de {doc.emisor}" if doc.emisor else ""
        lineas.append(f"{MARCA_SALUD} Receta{quien}:")
        lineas += [f"   • {_medicamento(m)}" for m in doc.medicamentos] or ["   • (no pude leer los medicamentos)"]
        if doc.fecha:
            lineas.append(f"   Control: {_dia(doc.fecha)}" + (f" a las {doc.hora}" if doc.hora else "") + ".")
        lineas.append("   La guardo en su agenda de hoy para que no se le pierda.")
    else:
        lineas.append(f"📄 {doc.resumen or _que_es(doc)}. Lo dejo anotado en su agenda de hoy.")
    falta = lo_que_falta(doc, hoy)
    cierre = (f"\n{falta}" if falta else
              "\n¿Está bien? Responda «sí» para guardarlo, o dígame qué corrijo.")
    if doc.tipo == "factura" and doc.vence and not doc.mensual and not falta:
        cierre += " Si es un pago de cada mes, dígame «todos los meses»."
    return "Esto es lo que leí en su foto:\n" + "\n".join(lineas) + cierre


def _medicamento(m: dict) -> str:
    return " ".join(x for x in (m.get("nombre"), m.get("dosis"), m.get("frecuencia"), m.get("duracion")) if x)


def a_ordenes(doc: Documento, hoy: date):
    """El documento confirmado → las mismas órdenes que dicta el jefe (ordenes.aplicar)."""
    from .minutos import soles
    from .ordenes import Orden
    if doc.tipo == "factura":
        r = recordar_el(doc, hoy) or hoy
        monto = f" ({soles(doc.monto)})" if doc.monto else ""
        vence = f", vence el {_dia(doc.vence)}" if doc.vence else ""
        return [Orden("hacer", texto=f"💳 Pagar {_que_es(doc)}{monto}{vence}", fecha=r.isoformat())]
    if doc.tipo == "citacion":
        return [Orden("ir", texto=f"📄 {_may(_que_es(doc))}", fecha=doc.fecha or hoy.isoformat(),
                      hora=doc.hora, lugar=doc.lugar)]
    if doc.tipo == "receta":
        meds = "; ".join(_medicamento(m) for m in doc.medicamentos) or "ver la foto de la receta"
        quien = f" de {doc.emisor}" if doc.emisor else ""
        o = [Orden("hacer", texto=f"{MARCA_SALUD} Receta{quien}: {meds}", fecha=hoy.isoformat())]
        if doc.fecha:
            o.append(Orden("ir", texto=f"{MARCA_SALUD} Control médico{quien}", fecha=doc.fecha, hora=doc.hora,
                           lugar=doc.lugar))
        return o
    return [Orden("hacer", texto=f"📄 {doc.resumen or _que_es(doc)}", fecha=hoy.isoformat())]


def pago_mensual(doc: Documento) -> dict | None:
    """«todos los meses» → {"dia": 28, "texto": "pagar el recibo de luz de Luz del Sur"} para ficha.pagos_mes."""
    if doc.tipo != "factura" or not doc.vence:
        return None
    return {"dia": date.fromisoformat(doc.vence).day, "texto": f"pagar {_que_es(doc)}"}


# ---------- la conversación: «¿está bien?» ----------

def _ll(t: str) -> str:
    from .configuracion import _ll as llano
    return " ".join(llano(t).split()).strip(" .!¡¿?")


def _si_no(t: str) -> bool | None:
    from .configuracion import _si_no
    if re.fullmatch(r"(cancela|cancelalo|borralo|olvidalo|dejalo|no lo guardes|no gracias)", t):
        return False
    return _si_no(t)


OFERTA = ("Esa foto no la puedo leer todavía: la función para leer sus recetas, facturas y citaciones está "
          "apagada. Si la activo, yo las anoto en su agenda y le recuerdo sus pagos. ¿La activo? Responda «sí» o «no».")
ACTIVADA = ("✅ Listo, activé la función para leer las fotos de sus recetas, facturas y citaciones. "
            "Por su privacidad no guardé la foto anterior: mándemela de nuevo, por favor.")


def pendientes(estado: dict) -> dict:
    return estado.setdefault("_documentos", {})


def guardar_pendiente(estado: dict, cliente_id: str, ahora: datetime, doc: Documento | None = None):
    """doc = None: le ofrecimos activar la función. Solo datos ya leídos (nunca la foto)."""
    pendientes(estado)[cliente_id] = {"desde": ahora, "doc": asdict(doc) if doc else None}


def tomar_pendiente(estado: dict, cliente_id: str, ahora: datetime) -> dict | None:
    p = pendientes(estado).get(cliente_id)
    if p and ahora - p["desde"] > VIGENCIA:
        pendientes(estado).pop(cliente_id, None)
        return None
    return p


_MENSUAL = re.compile(r"\b(todos los meses|cada mes|mensual|es mensual|es de cada mes)\b")
_MONTO = re.compile(r"\b(?:monto|total|son|es de|importe)\b[^\d]*(\d+(?:[.,]\d{1,2})?)")


def corregir_sin_ia(doc: Documento, texto: str, hoy: date) -> bool:
    """Correcciones que se entienden sin IA: «todos los meses», el monto, la dirección o la fecha que faltaba."""
    t = _ll(texto)
    if _MENSUAL.search(t):
        doc.mensual = True
        return True
    m = _MONTO.search(t)
    if m and doc.tipo == "factura":
        doc.monto = round(float(m.group(1).replace(",", ".")), 2)
        return True
    falta = lo_que_falta(doc, hoy)
    if falta == "¿En qué dirección es?" and texto.strip():
        doc.lugar = re.sub(r"(?i)^(es en|en|la direcci[oó]n es|direcci[oó]n:?|queda en)\s+", "", texto.strip()).strip(" .")
        return True
    if falta in ("¿Para qué fecha es el pago?", "¿Qué día es?"):
        f = leer_fecha(texto, hoy)
        if f:
            if doc.tipo == "factura":
                doc.vence = f
            else:
                from .ordenes_simples import _hora
                doc.fecha, doc.hora = f, doc.hora or _hora(texto)
            return True
    return False


_MESES = {m: i for i, m in enumerate(("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
                                       "septiembre", "octubre", "noviembre", "diciembre"), 1)}


def leer_fecha(texto: str, hoy: date) -> str:
    """'el 28', 'el 28 de diciembre', '30/12', 'mañana', 'el lunes' → AAAA-MM-DD (la próxima vez que toca)."""
    from .ordenes_simples import _fecha
    t = _ll(texto).replace("setiembre", "septiembre")
    m = re.search(r"\b(\d{1,2})\s*(?:/|-|de\s+)(\d{1,2}|" + "|".join(_MESES) + r")\b(?:\s*(?:/|-|de(?:l)?\s+)(\d{4}))?", t)
    if m:
        d, mes = int(m.group(1)), int(m.group(2)) if m.group(2).isdigit() else _MESES[m.group(2)]
        anio = int(m.group(3)) if m.group(3) else hoy.year
        try:
            f = date(anio, mes, d)
        except ValueError:
            return ""
        if not m.group(3) and f < hoy:
            f = f.replace(year=hoy.year + 1)
        return f.isoformat()
    m = re.search(r"\b(?:el|para el|hasta el|dia)\s+(\d{1,2})\b(?!\s*(?:de la|am|pm|:))", t)
    if m:
        d = int(m.group(1))
        mes, anio = hoy.month, hoy.year
        for _ in range(2):
            try:
                f = date(anio, mes, d)
                if f >= hoy:
                    return f.isoformat()
            except ValueError:
                pass
            mes, anio = (1, anio + 1) if mes == 12 else (mes + 1, anio)
        return ""
    return _fecha(texto, hoy)


async def corregir_con_ia(api_key: str, modelo: str, doc: Documento, texto: str, hoy: date) -> Documento | None:
    """Otra corrección («no, es el 30 a las 10», «el doctor es Ramos»): Gemini sobre el JSON, sin la foto."""
    if not api_key:
        return None
    d = await _gemini(api_key, modelo, [
        "Datos ya leídos del documento (JSON):\n" + json.dumps(asdict(doc), ensure_ascii=False) +
        "\nEl profesional corrige: «" + texto[:500] + "». Devuelve el JSON completo ya corregido."], hoy)
    if not d:
        return None
    nuevo = Documento.de_dict(d)
    nuevo.mensual = doc.mensual
    return nuevo


async def responder(libreta, avisos, ficha: Ficha, texto: str, ahora: datetime, estado: dict,
                    api_key: str = "", modelo: str = "") -> dict | None:
    """Su respuesta a «¿la activo?» o a «¿está bien?». None = no había nada esperando: sigue el flujo normal."""
    p = tomar_pendiente(estado, ficha.cliente_id, ahora)
    if not p:
        return None
    t = _ll(texto)
    sn = _si_no(t)
    if p["doc"] is None:                      # le ofrecimos activar la función
        if sn is None:
            pendientes(estado).pop(ficha.cliente_id, None)   # habló de otra cosa: no insistimos
            return None
        pendientes(estado).pop(ficha.cliente_id, None)
        if sn:
            ficha.habilidades[HABILIDAD] = True
            await libreta.guardar_ficha(ficha)
            return {"respuesta": ACTIVADA}
        return {"respuesta": "Entendido, no la activo. Si cambia de idea, escríbame «activa leer fotos»."}
    doc = Documento(**p["doc"])
    hoy = ahora.date()
    if sn is False:
        pendientes(estado).pop(ficha.cliente_id, None)
        return {"respuesta": "Listo, no guardé nada de esa foto."}
    if sn and not _MENSUAL.search(t):
        if lo_que_falta(doc, hoy):            # «sí» no basta: le vuelve a pedir lo que falta
            return {"respuesta": lo_que_falta(doc, hoy)}
        pendientes(estado).pop(ficha.cliente_id, None)
        return {"respuesta": await guardar(libreta, ficha, doc, ahora, avisos)}
    # una corrección (o el dato que faltaba)
    if not corregir_sin_ia(doc, texto, hoy):
        nuevo = await corregir_con_ia(api_key, modelo, doc, texto, hoy)
        if not nuevo:
            return {"respuesta": "No le entendí la corrección. Dígamela así: «el monto es 150», «vence el 28» o "
                                 "«es en Av. Arequipa 123». O responda «sí» para guardarlo como está."}
        doc = nuevo
    guardar_pendiente(estado, ficha.cliente_id, ahora, doc)
    return {"respuesta": propuesta(doc, hoy)}


async def guardar(libreta, ficha: Ficha, doc: Documento, ahora: datetime, avisos=None) -> str:
    from .ordenes import aplicar
    hechas = await aplicar(libreta, ficha, a_ordenes(doc, ahora.date()), ahora, avisos=avisos)
    if doc.mensual and (pm := pago_mensual(doc)):
        if not any(int(x.get("dia", 0)) == pm["dia"] and x.get("texto") == pm["texto"] for x in ficha.pagos_mes):
            ficha.pagos_mes.append(pm)
            await libreta.guardar_ficha(ficha)
        hechas.append(f"Y cada mes, el {pm['dia']}, le recuerdo {pm['texto']} un día antes.")
    return "✅ Guardado:\n" + "\n".join(f"• {h}" for h in hechas)


_ACTIVAR = re.compile(r"(activa|activar|prende|enciende)( la funcion( para)?)? (leer|lectura de) (las )?(fotos|documentos|"
                      r"recetas|facturas)")
_APAGAR = re.compile(r"(desactiva|desactivar|apaga|apagar)( la funcion( para)?)? (leer|lectura de) (las )?(fotos|documentos|"
                     r"recetas|facturas)")


def activar_por_texto(ficha: Ficha, texto: str) -> str:
    """«activa leer fotos» / «apaga leer fotos» por WhatsApp. '' si no es eso."""
    t = _ll(texto)
    if _ACTIVAR.search(t):
        ficha.habilidades[HABILIDAD] = True
        return "✅ Activé la función: mándeme la foto de su receta, factura o citación y yo la anoto."
    if _APAGAR.search(t):
        ficha.habilidades[HABILIDAD] = False
        return "✅ Apagué la función para leer fotos."
    return ""
