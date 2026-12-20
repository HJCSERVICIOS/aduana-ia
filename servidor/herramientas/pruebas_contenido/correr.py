"""~200 pruebas de CONTENIDO de Secretaria VIP, con Gemini real (Héctor 19/20-dic).

Se corre DENTRO del contenedor del bot (usa su GOOGLE_API_KEY, que nunca se imprime):
  docker compose cp herramientas/pruebas_contenido bot:/srv/pc
  docker compose exec -T bot python /srv/pc/correr.py [--solo ordenes,voz,whatsapp,documentos,leer,terceros]
Todo pasa por la API real de la secretaria (/secretaria/ordenes-voz, /nota-voz, /whatsapp, /documento) con
una libreta en memoria y un cliente de prueba «p200»: no toca las fichas reales ni manda nada a nadie
(los WhatsApp y llamadas que saldrían se CAPTURAN y se revisa su texto). Informe: /srv/datos/pruebas-*.md
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
import unicodedata
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path

sys.path.insert(0, "/srv")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).parent))

import httpx  # noqa: E402
from fastapi import FastAPI  # noqa: E402

from casos import DOCUMENTOS, ORDENES, PREVIO, VOZ_DISTINTO, WHATSAPP  # noqa: E402
from secretaria import aviso_voz, documentos, resumen, respuestas, voz  # noqa: E402
from secretaria.agenda import LIMA  # noqa: E402
from secretaria.api import crear_router  # noqa: E402
from secretaria.libreta import LibretaMemoria  # noqa: E402
from secretaria.modelos import Cita, Ficha, LlamadaDia, Recado, Tarea  # noqa: E402

AQUI = Path(__file__).parent
CLIENTE = "p200"
MOVIL = "911000001"
DIAS = {"lun": 0, "mar": 1, "mie": 2, "jue": 3, "vie": 4, "sab": 5, "dom": 6}


def llano(t: str) -> str:
    t = unicodedata.normalize("NFD", str(t or "").lower())
    return " ".join("".join(c for c in t if unicodedata.category(c) != "Mn").split())


def hoy() -> date:
    return datetime.now(LIMA).date()


def fecha(spec: str) -> str:
    h = hoy()
    if spec.startswith("+"):
        return (h + timedelta(days=int(spec[1:]))).isoformat()
    if spec in DIAS:
        return (h + timedelta(days=(DIAS[spec] - h.weekday() - 1) % 7 + 1)).isoformat()
    return spec


class Capturador:
    """En vez de mandar a n8n (WhatsApp/llamadas), guarda lo que se habría enviado."""
    def __init__(self):
        self.eventos: list[tuple[str, dict]] = []

    async def enviar(self, evento: str, datos: dict):
        self.eventos.append((evento, datos))


def ficha_base(**extra) -> Ficha:
    horario = {d: ["07:00-21:00"] for d in DIAS}
    f = Ficha(cliente_id=CLIENTE, negocio="Consultorio Ramos", profesional="el doctor Luis Ramos", rubro="medico",
              nombre="Luis Ramos", tratamiento="doctor", genero="m", movil=MOVIL, plan="ilimitado",
              configurada=True, horario=horario, horario_atencion="00:00-23:59",
              habilidades={"leer_documentos": True, "responder_al_toque": True},
              ultimo_mensaje=datetime.now(LIMA).isoformat())
    for k, v in extra.items():
        setattr(f, k, v)
    return f


class Mundo:
    def __init__(self, **extra):
        self.lib = LibretaMemoria([ficha_base(**extra)])
        self.avisos = Capturador()
        self.estado = {"libreta": self.lib, "avisos": self.avisos}
        app = FastAPI()

        @app.exception_handler(Exception)
        async def _error(_req, exc):   # que el informe diga POR QUÉ falló (cuota de Gemini, etc.)
            from fastapi.responses import JSONResponse
            return JSONResponse({"detail": f"{type(exc).__name__}: {str(exc)[:160]}"}, status_code=500)
        app.include_router(crear_router(self.estado, lambda *_: None, lambda *_: None))
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://p", timeout=120)

    @property
    def ficha(self) -> Ficha:
        return self.lib.fichas[CLIENTE]

    async def post(self, ruta: str, **kw) -> dict:
        r = await self.http.post(ruta, **kw)
        try:
            return r.json() | {"_status": r.status_code}
        except Exception:
            return {"_status": r.status_code, "_texto": r.text[:300]}


async def sembrar_dia(m: Mundo):
    """Un día normal: 4 llamadas reales + 1 spam, 2 recados, una cita a las 10 y una llamada pendiente."""
    d = hoy()
    def a(h, mi):
        return datetime.combine(d, dtime(h, mi), LIMA)
    for ll in [LlamadaDia(CLIENTE, a(9, 15), "987111222", "secretaria", "Ernesto García",
                          "dejó mensaje: necesita el presupuesto de la obra"),
               LlamadaDia(CLIENTE, a(10, 40), "987333444", "secretaria", "Rosa Gómez", "pidió cita para el lunes"),
               LlamadaDia(CLIENTE, a(11, 0), "014445566", "spam", "", "robot de cobranza"),
               LlamadaDia(CLIENTE, a(15, 20), "987555666", "secretaria", "Marco Díaz",
                          "dejó mensaje: dolor fuerte en la rodilla", urgente=True),
               LlamadaDia(CLIENTE, a(16, 5), "987222333", "buzon", "", "mensaje en el buzón")]:
        await m.lib.registrar_llamada(ll)
    await m.lib.crear_recado(Recado("", CLIENTE, "Carmen Suárez", "su sentencia sale el jueves",
                                    vence=datetime.now(LIMA) + timedelta(days=7)))
    await m.lib.crear_recado(Recado("", CLIENTE, "Luis Torres", "su informe está listo",
                                    vence=datetime.now(LIMA) + timedelta(days=7)))
    await m.lib.guardar_cita(Cita(CLIENTE, a(10, 0), a(10, 30), "Carla Ríos", "987999000", "control"))
    await m.lib.crear_tarea(Tarea(CLIENTE, "llamar a Pedro Ramos", d, "Pedro Ramos", hora="17:00", tipo="llamar"))


# ---------------- verificación de órdenes contra lo ANOTADO ----------------

async def lo_anotado(m: Mundo) -> dict:
    return {"recados": [(r.para_nombre, r.texto) for r in await m.lib.recados(CLIENTE)],
            "tareas": [(t.tipo, t.fecha.isoformat(), t.hora, f"{t.texto} {t.contacto} {t.lugar}") for t in m.lib.tareas],
            "citas": [(c.nombre, c.inicio.date().isoformat(), c.inicio.strftime("%H:%M")) for c in m.lib.citas],
            "pases": [p.get("nombre", "") for p in m.ficha.pase_directo],
            "aviso": m.ficha.aviso_del_dia, "contactos": dict(m.ficha.contactos), "trato": m.ficha.tratamiento}


def revisar_orden(esperado: list, antes: dict, despues: dict, resp: dict) -> list[str]:
    fallas = []
    nuevo = {k: [x for x in despues[k] if x not in antes[k]] for k in ("recados", "tareas", "citas")}
    for e in esperado:
        clase = e[0]
        if clase == "recado":
            if not any(e[1] in llano(n) and e[2] in llano(t) for n, t in nuevo["recados"]):
                fallas.append(f"falta recado para «{e[1]}» con «{e[2]}»")
        elif clase == "tarea":
            tipos, f, h, pal = e[1].split("|"), fecha(e[2]), e[3], e[4]
            ok = [t for t in nuevo["tareas"] if t[0] in tipos and t[1] == f and (h == "*" or t[2] == h)
                  and pal in llano(t[3])]
            if not ok:
                fallas.append(f"falta pendiente {e[1]} {f} {h} «{pal}»")
        elif clase == "cita":
            if not any(e[1] in llano(n) and d == fecha(e[2]) and h == e[3] for n, d, h in nuevo["citas"]):
                fallas.append(f"falta cita «{e[1]}» {fecha(e[2])} {e[3]}")
        elif clase == "pase":
            if not any(e[1] in llano(p) for p in despues["pases"]):
                fallas.append(f"falta pase directo «{e[1]}»")
        elif clase == "sin_pase":
            if any(e[1] in llano(p) for p in despues["pases"]):
                fallas.append(f"sigue el pase directo «{e[1]}»")
        elif clase == "aviso":
            if e[1] and e[1] not in llano(despues["aviso"]):
                fallas.append(f"aviso sin «{e[1]}»: «{despues['aviso']}»")
            if not e[1] and despues["aviso"]:
                fallas.append(f"no borró el aviso: «{despues['aviso']}»")
        elif clase == "contacto":
            if not any(e[1] in llano(n) and e[2] in re.sub(r"\D", "", v) for n, v in despues["contactos"].items()):
                fallas.append(f"falta contacto «{e[1]}» {e[2]}")
        elif clase == "trato":
            if llano(despues["trato"]) != e[1]:
                fallas.append(f"trato «{despues['trato']}» en vez de «{e[1]}»")
        elif clase in ("nada", "apellido"):
            if any(nuevo.values()) or despues["pases"] != antes["pases"] or despues["aviso"] != antes["aviso"]:
                fallas.append(f"anotó algo que no debía: { {k: v for k, v in nuevo.items() if v} }")
            if clase == "apellido" and "apellido" not in llano(json.dumps(resp, ensure_ascii=False)):
                fallas.append("no preguntó el apellido")
    if resp.get("_status") != 200:
        fallas.append(f"HTTP {resp.get('_status')}: {resp.get('detail') or resp.get('_texto')}")
    return fallas


async def una_orden(caso, por_voz: bool) -> dict:
    cid, frase, esperado = caso
    if por_voz:
        esperado = VOZ_DISTINTO.get(cid, esperado)
    m = Mundo(**PREVIO.get(cid, {}))
    antes = await lo_anotado(m)
    t0 = time.perf_counter()
    if por_voz:
        audio = (AQUI / "audios" / f"{cid}.ogg").read_bytes()
        resp = await m.post(f"/secretaria/nota-voz?cliente_id={CLIENTE}", content=audio,
                            headers={"content-type": "audio/ogg"})
    else:
        resp = await m.post("/secretaria/ordenes-voz", json={"cliente_id": CLIENTE, "texto": frase})
    seg = time.perf_counter() - t0
    despues = await lo_anotado(m)
    fallas = revisar_orden(esperado, antes, despues, resp)
    return {"id": ("v" if por_voz else "t") + cid[1:], "frase": frase, "ok": not fallas, "fallas": fallas,
            "seg": round(seg, 1), "respuesta": (resp.get("respuesta") or "")[:400],
            "voz": bool(resp.get("voz")) if not por_voz else None}


# ---------------- WhatsApp del jefe ----------------

async def un_whatsapp(caso) -> dict:
    cid, texto, esperado = caso
    m = Mundo(vacaciones_hasta="si" if cid == "w22" else "")
    await sembrar_dia(m)
    t0 = time.perf_counter()
    resp = await m.post("/secretaria/whatsapp", json={"cliente_id": CLIENTE, "texto": texto})
    seg = time.perf_counter() - t0
    todo = llano(json.dumps({k: v for k, v in resp.items() if k != "_status"}, ensure_ascii=False))
    fallas = []
    for e in esperado:
        if e.startswith("!"):
            if e[1:] in todo:
                fallas.append(f"no debía decir «{e[1:]}»")
        elif not any(x in todo for x in e.split("|")):
            fallas.append(f"falta «{e}»")
    if resp.get("_status") != 200:
        fallas.append(f"HTTP {resp.get('_status')}: {resp.get('detail') or resp.get('_texto')}")
    return {"id": cid, "frase": texto, "ok": not fallas, "fallas": fallas, "seg": round(seg, 1),
            "respuesta": (resp.get("respuesta") or resp.get("_texto") or "")[:500]}


# ---------------- documentos (fotos) ----------------

def revisar_doc(doc, tipo: str, esp: dict, lectura: str) -> list[str]:
    if not doc:
        return ["no pudo leer la foto"]
    fallas = []
    if doc.tipo != tipo:
        fallas.append(f"tipo «{doc.tipo}» en vez de «{tipo}»")
    if "monto" in esp:
        validos = [float(x) for x in str(esp["monto"]).split("|")]
        if not any(abs(doc.monto - v) < 0.01 for v in validos):
            fallas.append(f"monto {doc.monto} en vez de {esp['monto']}")
    for k in ("vence", "fecha", "hora"):
        if k in esp and getattr(doc, k) != esp[k]:
            fallas.append(f"{k} «{getattr(doc, k)}» en vez de «{esp[k]}»")
    if "emisor" in esp and not any(x in llano(doc.emisor + " " + doc.asunto) for x in esp["emisor"].split("|")):
        fallas.append(f"emisor «{doc.emisor}» sin «{esp['emisor']}»")
    if "meds" in esp and len(doc.medicamentos) != esp["meds"]:
        fallas.append(f"{len(doc.medicamentos)} medicamentos en vez de {esp['meds']}")
    if "med" in esp and not any(esp["med"] in llano(x.get("nombre")) for x in doc.medicamentos):
        fallas.append(f"no encontró «{esp['med']}»")
    # lo que la secretaria le dice (y le lee por voz): tiene que traer el dato clave
    lt = llano(lectura)
    cifras = re.sub(r"[.,\s]", "", lt)          # «S/1.240,80» (formato peruano) → «124080»
    if "monto" in esp and not any(x.split(".")[0] in cifras for x in str(esp["monto"]).split("|")):
        fallas.append("la lectura no dice el monto")
    if "med" in esp and esp["med"] not in lt:
        fallas.append("la lectura no nombra el medicamento")
    return fallas


async def un_documento(caso) -> dict:
    cid, tipo, _lineas, esp = caso
    imagen = (AQUI / "fotos" / f"{cid}.jpg").read_bytes()
    t0 = time.perf_counter()
    try:
        doc = await documentos.leer(os.environ["GOOGLE_API_KEY"], imagen, "image/jpeg", voz.MODELO_TEXTO, hoy())
        lectura = documentos.propuesta(doc, hoy()) if doc else ""
    except Exception as e:   # noqa: BLE001
        doc, lectura = None, f"ERROR {type(e).__name__}: {e}"
    seg = time.perf_counter() - t0
    fallas = revisar_doc(doc, tipo, esp, lectura)
    if lectura.startswith("ERROR"):
        fallas.append(lectura[:200])
    leido = {k: getattr(doc, k) for k in ("tipo", "emisor", "monto", "vence", "fecha", "hora")} if doc else {}
    if doc and doc.medicamentos:
        leido["medicamentos"] = [x["nombre"] for x in doc.medicamentos]
    return {"id": cid, "frase": tipo, "ok": not fallas, "fallas": fallas, "seg": round(seg, 1),
            "respuesta": f"{leido} | {lectura[:300]}"}


async def documento_completo(cid: str) -> dict:
    """Foto por la API + «sí» por WhatsApp: tiene que quedar anotado (recordatorio/pago/cita)."""
    m = Mundo()
    imagen = (AQUI / "fotos" / f"{cid}.jpg").read_bytes()
    r1 = await m.post(f"/secretaria/documento?celular={MOVIL}", content=imagen, headers={"content-type": "image/jpeg"})
    antes = (len(m.lib.tareas), len(m.ficha.pagos_mes), len(m.lib.citas))
    r2 = await m.post("/secretaria/whatsapp", json={"cliente_id": CLIENTE, "texto": "sí"})
    despues = (len(m.lib.tareas), len(m.ficha.pagos_mes), len(m.lib.citas))
    fallas = []
    if r1.get("_status") != 200 or not r1.get("respuesta"):
        fallas.append(f"la foto no se leyó por la API: {r1}")
    if despues == antes:
        fallas.append("después del «sí» no quedó nada anotado")
    return {"id": f"{cid}-api", "frase": "foto por WhatsApp + «sí»", "ok": not fallas, "fallas": fallas, "seg": 0,
            "respuesta": f"{(r1.get('respuesta') or '')[:200]} → {(r2.get('respuesta') or '')[:200]}"}


# ---------------- leer en voz alta, recordatorios, mensajes y llamadas a terceros ----------------

MENSAJES = [
    {"nombre": "Ernesto García", "celular": "987654321", "mensaje": "necesita el presupuesto de la obra para mañana"},
    {"nombre": "Rosa Gómez", "celular": "912345678", "mensaje": "quiere cambiar su cita del lunes al martes"},
    {"nombre": "Marco Díaz", "celular": "998877665", "mensaje": "tiene dolor fuerte en la rodilla", "urgente": True},
    {"nombre": "Ana Vargas", "celular": "", "mensaje": "pregunta si ya firmó el contrato"},
    {"nombre": "", "celular": "987222333", "mensaje": "llamó y no dejó nombre"},
    {"nombre": "Julia Mendoza", "celular": "955444333", "mensaje": "confirma la cita del viernes", "empresa": "Clínica San Pablo"},
    {"nombre": "Luis Torres", "celular": "944333222", "mensaje": "va a pasar a recoger el informe a las 4"},
    {"nombre": "Carmen Suárez", "celular": "933222111", "mensaje": "pregunta cuándo sale su sentencia"},
]


def caso(cid, frase, fallas, respuesta="", seg=0.0):
    return {"id": cid, "frase": frase, "ok": not fallas, "fallas": fallas, "seg": round(seg, 1), "respuesta": respuesta[:500]}


async def leer_en_voz() -> list[dict]:
    out = []
    ahora = datetime.now(LIMA).replace(hour=10, minute=15)
    f = ficha_base()
    for i, msj in enumerate(MENSAJES, 1):
        g = aviso_voz.guion(f, msj, ahora)
        lg, fallas = llano(g), []
        if msj["nombre"] and llano(msj["nombre"]) not in lg:
            fallas.append("no dice el nombre")
        if not msj["nombre"] and "no dio su nombre" not in lg:
            fallas.append("no dice que no dio su nombre")
        if llano(msj["mensaje"]).split()[-1] not in lg:
            fallas.append("no dice el mensaje completo")
        if msj["celular"] and aviso_voz.numero_hablado(msj["celular"]) not in g:
            fallas.append("no dice el número en grupos de 3")
        if msj.get("urgente") and "urgente" not in lg:
            fallas.append("no dice que es urgente")
        if "10:15" not in g:
            fallas.append("no dice la hora")
        out.append(caso(f"l{i:02d}", f"nota de voz: mensaje de {msj['nombre'] or 'sin nombre'}", fallas, g))
    ogg = await aviso_voz.sintetizar("Doctor, lo llamó Ernesto García a las 10:15.")
    out.append(caso("l09", "generar la nota de voz (audio)", [] if ogg else
                    ["no se generó el audio: Piper no está instalado en el contenedor (solo sale el texto)"], ogg or ""))
    # agenda del día y quién llamó, como se las lee al jefe por teléfono (leer_mi_dia) o por WhatsApp
    m = Mundo()
    await sembrar_dia(m)
    ag = await resumen.agenda_de_hoy(m.lib, m.ficha, hoy())
    la = llano(ag)
    out.append(caso("l10", "agenda del día", [x for x in ["10:00 cita con carla rios", "pedro ramos", "2 recado"]
                                              if x not in la], ag))
    rs = await resumen.resumen_del_dia(m.lib, m.ficha, hoy())
    lr = llano(rs)
    out.append(caso("l11", "resumen de quién llamó", [x for x in ["4 llamada", "ernesto garcia", "presupuesto",
                                                                  "marco diaz", "urgente", "987222333", "1 robot"]
                                                      if x not in lr], rs))
    r = await m.post("/secretaria/ordenes-voz", json={"cliente_id": CLIENTE, "texto": "¿Quién me llamó hoy?"})
    lv = llano(r.get("voz", ""))
    out.append(caso("l12", "«¿quién me llamó hoy?» dicho por voz", [x for x in ["ernesto garcia", "rosa gomez", "marco diaz"]
                                                                    if x not in lv] + ([] if r.get("voz") else ["sin voz"]),
                    r.get("voz", "")))
    r = await m.post("/secretaria/ordenes-voz", json={"cliente_id": CLIENTE, "texto": "¿Llamó Marco Díaz?"})
    out.append(caso("l13", "«¿llamó Marco Díaz?» por voz", [] if "rodilla" in llano(r.get("voz", "")) else
                    ["no lee el mensaje de Marco Díaz"], r.get("voz", "")))
    # «llámala a las 8»: queda como pendiente con hora y a las 7:50 le avisa al jefe
    m = Mundo()
    r = await m.post("/secretaria/ordenes-voz", json={"cliente_id": CLIENTE,
                                                      "texto": "Recuérdame llamar a Julia Mendoza mañana a las 8 de la mañana"})
    t = [x for x in m.lib.tareas if "mendoza" in llano(x.texto + x.contacto)]
    out.append(caso("l14", "«recuérdame llamar a Julia Mendoza mañana a las 8»: anotado",
                    [] if t and t[0].hora == "08:00" and t[0].fecha == hoy() + timedelta(days=1) else
                    [f"no quedó para mañana 08:00: {[(x.fecha, x.hora) for x in t]}"], r.get("respuesta", "")))
    a_las = datetime.combine(hoy() + timedelta(days=1), dtime(7, 51), LIMA)
    await resumen.recordatorios(m.lib, m.avisos, m.ficha, a_las)
    ev = [d for e, d in m.avisos.eventos if e == "secretaria_recordatorio"]
    out.append(caso("l15", "a las 7:51 le avisa al jefe «recuerde llamar a Julia Mendoza a las 8»",
                    [] if ev and "mendoza" in llano(ev[0]["texto"]) and "8" in ev[0]["texto"] else
                    [f"no salió el recordatorio: {m.avisos.eventos}"], ev[0]["texto"] if ev else ""))
    # timbrazo de coordinación de las 8 am (la central llama al jefe)
    m = Mundo(ultimo_mensaje="")
    await resumen.llamadas_de_coordinacion(m.lib, m.avisos, m.ficha,
                                           datetime.combine(hoy() + timedelta(days=1), dtime(8, 0), LIMA), set())
    ev = [d for e, d in m.avisos.eventos if e == "secretaria_timbrazo"]
    out.append(caso("l16", "8:00 la central arma la llamada de coordinación al jefe",
                    [] if ev and ev[0]["celular"] == MOVIL else [f"no armó el timbrazo: {m.avisos.eventos}"],
                    ev[0]["si_contesta"] if ev else ""))
    return out


async def terceros() -> list[dict]:
    """Mensajes y llamadas a los pacientes/clientes del profesional (se arman y se capturan, no salen)."""
    out = []
    pend = [{"nombre": "Rosa Gómez", "numero": "912345678", "mensaje": "¿a qué hora me atiende el lunes?",
             "fecha": datetime.now(LIMA).isoformat(), "respuesta": "", "personal": False}]
    casos_ = [
        ("x01", "dile que sí, que venga el lunes a las 10", "secretaria_aviso_whatsapp", ["lunes", "10"]),
        ("x02", "Dile que no hay turno el lunes, que mejor el martes", "secretaria_aviso_whatsapp", ["martes"]),
        ("x03", "Llámala y dile que su receta está lista", "secretaria_devolver_llamada", ["receta"]),
        ("x04", "llámala y dile que la cita se cambió para el miércoles a las 4", "secretaria_devolver_llamada", ["miercoles"]),
        ("x05", "dile que me llame", "secretaria_aviso_whatsapp", ["llame"]),
    ]
    for cid, frase, evento, palabras in casos_:
        m = Mundo(por_responder=json.loads(json.dumps(pend)), habilidades={"responder_al_toque": True,
                                                                          "enviar_mensajes": True})
        r = await m.post("/secretaria/ordenes-voz", json={"cliente_id": CLIENTE, "texto": frase})
        if "direccion" in llano(r.get("respuesta", "")):   # pide la dirección de la cita: se la damos
            r = await m.post("/secretaria/ordenes-voz", json={"cliente_id": CLIENTE, "texto": "en el consultorio"})
        ev = [d for e, d in m.avisos.eventos if e == evento]
        texto = (ev[0].get("texto") or ev[0].get("dice") or "") if ev else ""
        fallas = [] if ev and ev[0].get("numero") == "912345678" else [f"no armó «{evento}» a Rosa Gómez: {m.avisos.eventos}"]
        fallas += [f"el mensaje no dice «{p}»" for p in palabras if ev and p not in llano(texto)]
        out.append(caso(cid, frase, fallas, texto or r.get("respuesta", "")))
    # responder al toque: a quien deja un mensaje le llega «recibí su mensaje»
    for i, (nombre, num, msj) in enumerate([("Marco Díaz", "998877665", "tiene dolor fuerte en la rodilla"),
                                            ("Luis Torres", "944333222", "va a pasar por el informe")], 6):
        m = Mundo(habilidades={"responder_al_toque": True, "enviar_mensajes": True})
        await respuestas.anotar(m.lib, m.avisos, m.ficha, nombre, num, msj, datetime.now(LIMA))
        ev = [d for e, d in m.avisos.eventos if e == "secretaria_aviso_whatsapp"]
        out.append(caso(f"x{i:02d}", f"acuse «recibí su mensaje» a {nombre}",
                        [] if ev and ev[0]["numero"] == num and "recibi su mensaje" in llano(ev[0]["texto"]) else
                        [f"no armó el acuse: {m.avisos.eventos}"], ev[0]["texto"] if ev else ""))
    # recado con número y «mándeselo por WhatsApp ahora mismo»
    m = Mundo(recados_whatsapp=True, contactos={"Juan Pérez": "987654321"})
    await m.post("/secretaria/ordenes-voz", json={"cliente_id": CLIENTE,
                                                  "texto": "Si llama Juan Pérez dile que sus papeles ya están listos"})
    ev = [d for e, d in m.avisos.eventos if e == "secretaria_aviso_whatsapp"]
    out.append(caso("x08", "recado a Juan Pérez enviado al toque por WhatsApp",
                    [] if ev and ev[0]["numero"] == "987654321" and "papeles" in llano(ev[0]["texto"]) else
                    [f"no armó el WhatsApp: {m.avisos.eventos}"], ev[0]["texto"] if ev else ""))
    # ¿quién MARCA de verdad? Ningún proceso de la central escucha estos eventos: hoy van a n8n (sin flujo)
    import app as _app
    carpeta = Path(_app.__file__).parent
    marca = "".join(p.read_text() for p in carpeta.glob("*.py"))
    for cid, ev_, que in [("x09", "secretaria_devolver_llamada", "la central marca al paciente («llámala y dile…»)"),
                          ("x10", "secretaria_timbrazo", "la central marca al jefe a las 8, 9 y 10")]:
        out.append(caso(cid, que, [] if ev_ in marca else
                        ["la orden se arma pero NADIE marca: falta conectar el evento a Asterisk (Originate)"]))
    url = os.getenv("N8N_WEBHOOK_URL", "")
    estado_n8n = ""
    if url:
        try:
            async with httpx.AsyncClient(timeout=10) as c:
                estado_n8n = str((await c.post(url, json={"evento": "prueba_contenido"})).status_code)
        except Exception as e:  # noqa: BLE001
            estado_n8n = type(e).__name__
    out.append(caso("x11", "salida real de WhatsApp (n8n → Meta)", [] if estado_n8n == "200" else
                    [f"n8n responde {estado_n8n or 'sin URL'}: los WhatsApp se arman pero no salen"]))
    return out


async def principal(solo: set[str]):
    if not os.getenv("GOOGLE_API_KEY"):
        sys.exit("Falta GOOGLE_API_KEY")
    areas: dict[str, list[dict]] = {}
    sem = asyncio.Semaphore(int(os.getenv("PRUEBAS_EN_PARALELO", "1")))

    async def lim(coro):
        async with sem:
            await asyncio.sleep(float(os.getenv("PRUEBAS_PAUSA", "1.5")))   # el plan gratis de Gemini limita por minuto
            for intento in range(3):
                try:
                    return await coro()
                except Exception as e:  # noqa: BLE001
                    if intento == 2:
                        return {"id": "?", "frase": "", "ok": False, "fallas": [f"{type(e).__name__}: {e}"],
                                "seg": 0, "respuesta": ""}
                    await asyncio.sleep(5)

    if "ordenes" in solo:
        areas["Órdenes por texto"] = await asyncio.gather(*[lim(lambda c=c: una_orden(c, False)) for c in ORDENES])
    if "voz" in solo:
        areas["Órdenes por nota de voz"] = await asyncio.gather(*[lim(lambda c=c: una_orden(c, True)) for c in ORDENES])
    if "whatsapp" in solo:
        areas["WhatsApp del jefe"] = await asyncio.gather(*[lim(lambda c=c: un_whatsapp(c)) for c in WHATSAPP])
    if "documentos" in solo:
        docs = await asyncio.gather(*[lim(lambda c=c: un_documento(c)) for c in DOCUMENTOS])
        docs += [await documento_completo(x) for x in ("d01", "c01", "r01")]
        areas["Facturas, recibos, citaciones y recetas"] = docs
    if "leer" in solo:
        areas["Leer en voz alta, agenda y recordatorios"] = await leer_en_voz()
    if "terceros" in solo:
        areas["Mensajes y llamadas a pacientes/clientes"] = await terceros()
    lineas = [f"# Pruebas de contenido Secretaria VIP — {datetime.now(LIMA):%Y-%m-%d %H:%M}", ""]
    total = errores = 0
    for nombre, res in areas.items():
        malos = [x for x in res if not x["ok"]]
        total += len(res)
        errores += len(malos)
        seg = [x["seg"] for x in res if x["seg"]]
        lineas.append(f"## {nombre}: {len(res) - len(malos)} de {len(res)} bien, {len(malos)} con error"
                      + (f" (promedio {sum(seg) / len(seg):.1f} s)" if seg else ""))
        for x in res:
            lineas.append(f"- {'✅' if x['ok'] else '❌'} {x['id']} «{x['frase']}» {x['seg']} s"
                          + ("" if x["ok"] else f" — {'; '.join(x['fallas'])}"))
            if x.get("respuesta"):
                lineas.append(f"    ↳ {x['respuesta']}".replace("\n", " / "))
        lineas.append("")
    lineas.insert(1, f"TOTAL: {total} pruebas, {errores} con error")
    salida = f"{'/srv/datos' if Path('/srv/datos').is_dir() else '.'}/pruebas-{datetime.now(LIMA):%Y%m%d-%H%M}.md"
    Path(salida).write_text("\n".join(lineas), encoding="utf-8")
    for l in lineas:
        if l.startswith(("#", "TOTAL")) or "❌" in l:
            print(l[:300])
    print("Informe:", salida)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--solo", default="ordenes,voz,whatsapp,documentos,leer,terceros")
    principal_args = ap.parse_args()
    asyncio.run(principal(set(principal_args.solo.split(","))))
