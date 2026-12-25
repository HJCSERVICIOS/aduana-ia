"""Simulador de la Secretaria VIP: TODO el flujo sin línea telefónica, sin WhatsApp y sin Yape reales.

Héctor (15-dic, 8:56): "ármate todo el flujo y lo vamos a probar con simuladores".

Corre el mismo código de producción (las rutas /secretaria/*, los cobros, la conciliación del Yape, las
comisiones, la agenda y el resumen), pero:
- los WhatsApp que saldrían por n8n se muestran en "celulares" de pantalla (cliente, vendedora, empresa);
- la llamada se simula con un formulario (quién llama, cuánto dura, qué dice); la voz real se prueba
  aparte con Zoiper cuando esté la clave de Gemini;
- el aviso "te yapearon" y la captura del cliente se escriben a mano (sin Gemini, sin Yape real);
- hay un reloj que se adelanta (a las 9:00, a las 20:00, +1 día, +7 días) para ver agenda, resumen,
  fin de la prueba, cobro del mes y pago a vendedores sin esperar.

Uso:  python -m secretaria.simulador   → abrir http://localhost:8095/simulador
Todo vive en memoria: al reiniciar se borra. No toca Supabase, n8n, Asterisk ni la VPS.
"""

from __future__ import annotations

import base64
import re
import sys
import uuid
from collections import defaultdict
from datetime import date as _date_real
from datetime import datetime as _datetime_real
from datetime import timedelta
from pathlib import Path

import httpx
from loguru import logger
from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse

from . import configuracion, minutos
from .api import crear_router
from .vendedor_app import crear_router as crear_vender
from .emergencia import es_emergencia
from app.almacen import normalizar

from .libreta import LIMA, LibretaMemoria
from .modelos import LlamadaDia
from .ordenes import es_pase_directo_por_numero, es_pase_directo_por_nombre
from .ruteo import es_el_jefe
from .yape import Yapeo

# ---------------- reloj que se puede adelantar ----------------

_ADELANTO = [timedelta(0)]


class _Reloj(_datetime_real):
    @classmethod
    def now(cls, tz=None):
        return _datetime_real.now(tz) + _ADELANTO[0]


class _Hoy(_date_real):
    @classmethod
    def today(cls):
        return _Reloj.now(LIMA).date()


def _instalar_reloj():
    """Todos los módulos de la secretaria leen la hora de este reloj (solo dentro del simulador)."""
    for nombre, mod in list(sys.modules.items()):
        if not nombre.startswith("secretaria.") or nombre == __name__:
            continue
        if getattr(mod, "datetime", None) is _datetime_real:
            mod.datetime = _Reloj
        if getattr(mod, "date", None) is _date_real:
            mod.date = _Hoy


def ahora() -> _datetime_real:
    return _Reloj.now(LIMA)


_DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


def hora_texto() -> str:
    a = ahora()
    return f"{_DIAS[a.weekday()]} {a.strftime('%d/%m/%Y %H:%M')}"


# ---------------- los "celulares" donde caen los WhatsApp ----------------

EMPRESA = "empresa"


def _dur(s: int) -> str:
    return minutos.decir_tiempo(int(s)) if s else "0 s"


class Buzon:
    """Hace de n8n: cada aviso que la secretaria manda queda en el chat del celular que corresponde."""

    def __init__(self, libreta: LibretaMemoria):
        self.lib = libreta
        self.chats: dict[str, list[dict]] = defaultdict(list)
        self.http: httpx.AsyncClient | None = None
        self.imagenes: dict[str, bytes] = {}

    def poner(self, celular: str, de: str, texto: str = "", imagen: str = "", evento: str = "",
              botones: list | None = None):
        self.chats[celular or EMPRESA].append({"de": de, "texto": texto, "imagen": imagen, "evento": evento,
                                               "botones": botones or [], "hora": ahora().strftime("%d/%m %H:%M")})

    async def foto(self, ruta: str) -> str:
        """Saca la imagen en el momento (como la bajaría n8n) para que el chat guarde la de ese día."""
        if not ruta or not self.http:
            return ""
        r = await self.http.get(ruta)
        if r.status_code != 200:
            return ""
        clave = uuid.uuid4().hex[:10]
        self.imagenes[clave] = r.content
        return f"/simulador/img/{clave}.png"

    async def enviar(self, evento: str, datos: dict):
        ficha = await self.lib.ficha(datos.get("cliente_id", "")) if datos.get("cliente_id") else None
        cel = datos.get("celular") or (ficha.movil if ficha else "")
        texto = datos.get("texto", "")
        if evento == "secretaria_resumen":   # lo que pasó en una llamada (n8n lo arma así)
            partes = [f"recado entregado: {x}" for x in datos.get("recados_entregados", [])]
            partes += [f"mensaje: {m.get('mensaje')}" for m in datos.get("mensajes", [])]
            partes += [f"cita: {c}" for c in datos.get("citas", [])]
            if datos.get("transferida"):
                partes.append("te pasé la llamada")
            texto = (f"📞 Llamó {datos.get('nombre') or datos.get('numero')} "
                     f"({_dur(datos.get('duracion_s', 0))}). " + ("; ".join(partes) or "No dejó mensaje.")
                     + f" Le quedan {datos.get('minutos_quedan')} min.")
            if ficha and ficha.modo_aviso != "inmediato":
                cel = EMPRESA  # en modo "resumen" esto no le llega al cliente: va al resumen de la noche
                texto = "(registro interno, el cliente lo verá en su resumen de la noche) " + texto
        elif evento in ("secretaria_mensaje", "secretaria_urgente"):
            texto = texto or f"{'🚨 URGENTE ' if evento.endswith('urgente') else ''}📩 {datos.get('nombre')}: " \
                             f"{datos.get('mensaje')}"
        elif evento == "secretaria_emergencia":
            if datos.get("timbrar"):   # Héctor 16-dic: primero suena su celular, luego el WhatsApp
                self.poner(datos.get("celular", ""), "secretaria", "📳 (suena su celular: timbre de emergencia)",
                           evento="secretaria_timbrazo")
            texto = texto or (f"🚨 EMERGENCIA. Llama: {datos.get('nombre') or 'alguien'}"
                              + (f", número {datos.get('numero')}" if datos.get('numero') else "")
                              + f". Dice: «{datos.get('motivo', '')}». No le pasé la llamada: si desea, la devuelve; "
                                "si no, queda registrada en su archivo.")
        elif evento == "secretaria_timbrazo":
            texto = (f"📞 Llamada de «Mi Secretaria» ({datos.get('n', 1)}.ª llamada de coordinación). "
                     f"Si contesta, escucha: «{datos.get('si_contesta', '')}»")
        elif evento == "secretaria_aviso_whatsapp":   # sale del WhatsApp de la empresa hacia quien llamó
            cel = EMPRESA
            texto = (f"📤 Enviado desde el WhatsApp de la empresa a {datos.get('nombre')} ({datos.get('numero')}): "
                     f"«{datos.get('texto')}» (plantilla de servicio; si responde, no se le contesta por aquí)")
            datos = {**datos, "plantilla": False}
        elif evento == "secretaria_devolver_llamada":  # la central la llama de parte del profesional
            cel = EMPRESA
            texto = (f"📞 La central llamó a {datos.get('nombre')} ({datos.get('numero')}) y le dijo: "
                     f"«{datos.get('dice')}» (simulado: contestó)")
            if datos.get("recado_id"):
                await self.lib.marcar_entregado(datos["recado_id"])
        elif evento == "secretaria_directo":
            texto = texto or f"📲 Pase directo: {datos.get('nombre') or datos.get('numero')} te está llamando."
        elif evento == "secretaria_yape_por_revisar":
            cel = EMPRESA
            texto = (f"⚠️ Revisar a mano: captura de {datos.get('doctor')} por {minutos.soles(float(datos.get('monto') or 0))} "
                     f"y Yape de «{datos.get('nombre_yape')}» no calzan solos.")
        elif evento == "secretaria_configurar_pedida":
            cel = EMPRESA
            texto = "El cliente pidió configurar su secretaria por voz (su próxima llamada entra en ese modo)."
        if not texto:
            texto = f"[{evento}] " + ", ".join(f"{k}={v}" for k, v in datos.items() if k != "cliente_id")
        if datos.get("plantilla"):
            texto += "\n(plantilla pagada: WhatsApp la cobra, se descontó de sus minutos)"
        self.poner(cel, "secretaria", texto, await self.foto(datos.get("imagen", "")), evento, datos.get("botones"))
        if evento == "secretaria_comision":   # copia para la empresa: sabe qué le debe a quién
            self.poner(EMPRESA, "secretaria", "(copia) " + texto, "", evento)


# ---------------- la app del simulador ----------------

PAGINA = Path(__file__).with_name("simulador.html")
_OIDO: list = []


def transcribir(audio: bytes) -> str:
    """faster-whisper en CPU, en español. El modelo se carga una vez (la primera vez se descarga)."""
    import io
    import os
    from faster_whisper import WhisperModel
    if not _OIDO:
        _OIDO.append(WhisperModel(os.getenv("WHISPER_MODELO_SIMULADOR", "small"), device="cpu", compute_type="int8"))
    if not audio:
        return ""

    def leer(vad: bool) -> str:
        segmentos, _ = _OIDO[0].transcribe(io.BytesIO(audio), language="es", beam_size=1, vad_filter=vad,
                                           condition_on_previous_text=False, initial_prompt=_PISTA,
                                           without_timestamps=True,          # más rápido (Héctor 04:03)
                                           vad_parameters={"min_silence_duration_ms": 400})
        return " ".join(s.text.strip() for s in segmentos
                        if s.no_speech_prob < 0.6 or s.avg_logprob > -0.5).strip()
    # el filtro de voz a veces corta una voz bajita: si no sale nada, se vuelve a leer sin él.
    # Sin voz, Whisper "inventa": repite la pista o frases de YouTube. Eso se descarta.
    for vad in (True, False):
        t = leer(vad)
        if t and not alucinacion(t):
            return t
    return ""


# La pista ayuda a escribir bien nombres y palabras del guion (Héctor 04:03: «que escriba rápido, sin errores»).
_PISTA = ("Llamada a la secretaria de un profesional en Lima, Perú. Sí, no, femenina, masculina, doctora, "
          "ingeniero, abogado, contador, Carmen Suárez, María del Carmen, García, Pérez, Rodríguez, Quispe, "
          "citas, reuniones, buzón, WhatsApp.")
_INVENTOS = ("llamada a la secretaria de un profesional", "subtítulos", "subtitulos", "gracias por ver",
             "suscríbete", "suscribete", "amara.org")


def alucinacion(texto: str) -> bool:
    t = " ".join(texto.lower().split()).strip(" .")
    return not t or any(t.startswith(x.strip(" .")) or t == x.strip(" .") for x in _INVENTOS) \
        or _PISTA.lower().strip(" .") in t \
        or any(x in t for x in ("femenina, masculina, doctora", "citas, reuniones, buzón", "garcía, pérez, rodríguez"))


def crear_app() -> FastAPI:
    _instalar_reloj()
    from app.config import config
    if not config.secretaria_numero:
        config.secretaria_numero = "01 640 9000 (número de prueba)"
    if not config.secretaria_whatsapp:
        config.secretaria_whatsapp = "900000000"   # número de ejemplo del simulador
    lib = LibretaMemoria()
    buzon = Buzon(lib)
    estado: dict = {"libreta": lib, "avisos": buzon}
    app = FastAPI(title="Simulador Secretaria VIP")
    _proteger(app)
    app.include_router(crear_router(estado, lambda _t: None, lambda _r: None))
    app.include_router(crear_vender(estado))     # la página del vendedor: /vender
    # Las llamadas internas del simulador (WhatsApp, órdenes por voz…) también pasan por la clave: llevan la suya.
    import os
    interna = os.getenv("SIMULADOR_CLAVE", "")
    cabeceras = {"authorization": "Basic " + base64.b64encode(f"simulador:{interna}".encode()).decode()} \
        if interna else {}
    buzon.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://sim", headers=cabeceras)
    enviados: set = set()
    r = APIRouter(prefix="/simulador")

    @r.get("", response_class=HTMLResponse)
    async def pagina():
        # el micrófono del navegador solo se permite si la página lo pide para sí misma
        return HTMLResponse(PAGINA.read_text(encoding="utf-8"), headers={"Permissions-Policy": "microphone=(self)",
                                                                        "Cache-Control": "no-store"})

    @r.get("/img/{clave}.png")
    async def img(clave: str):
        from fastapi.responses import Response
        if clave not in buzon.imagenes:
            raise HTTPException(404)
        return Response(buzon.imagenes[clave], media_type="image/png")

    @r.get("/estado")
    async def ver_estado():
        clientes = []
        for f in await lib.todas_las_fichas():
            s = await minutos.saldo(lib, f, ahora())
            from .cobro import fin_prueba
            clientes.append({"id": f.cliente_id, "nombre": f.nombre, "trato": f.profesional, "celular": f.movil,
                             "plan": f.plan, "pagado_hasta": f.pagado_hasta,
                             "fin_prueba": (fin_prueba(f) or "") and fin_prueba(f).isoformat(),
                             "queda": minutos.decir_tiempo(s.queda_s), "usados": minutos.decir_tiempo(s.usados_s),
                             "agotado": s.agotado, "vendedor": f.vendedor, "aviso": f.aviso_del_dia})
        vendedores = []
        for v in lib.vendedores.values():
            from .comisiones import cuenta, estado_de_clientes
            c = cuenta([m for m in lib.movimientos if m.codigo == v.codigo], v, ahora().strftime("%Y-%m"))
            vendedores.append({"celular": v.celular, **c,
                               "sus_clientes": await estado_de_clientes(lib, v.codigo, ahora().date())})
        return {"hora": hora_texto(), "clientes": clientes, "vendedores": vendedores,
                "chats": buzon.chats}

    @r.post("/reloj")
    async def reloj(p: dict):
        """Adelanta el reloj minuto a minuto, corriendo lo mismo que el programador de la VPS."""
        destino = ahora()
        if p.get("hasta"):
            h, m = (int(x) for x in p["hasta"].split(":"))
            destino = destino.replace(hour=h, minute=m, second=0, microsecond=0)
            if destino <= ahora():
                destino += timedelta(days=1)
        destino += timedelta(days=int(p.get("dias", 0)), minutes=int(p.get("minutos", 0)))
        if destino - ahora() > timedelta(days=40):
            raise HTTPException(400, "Máximo 40 días de una vez")
        t = ahora().replace(second=0, microsecond=0)
        from .resumen import revisar
        while t < destino:
            t += timedelta(minutes=1)
            _ADELANTO[0] = t - _datetime_real.now(LIMA)
            await revisar(lib, buzon, t, enviados)
        return {"hora": hora_texto()}

    @r.post("/whatsapp")
    async def whatsapp(p: dict):
        """El cliente escribe por WhatsApp a su secretaria."""
        f = await lib.ficha(p["cliente_id"])
        if not f:
            raise HTTPException(404, "Cliente no registrado")
        buzon.poner(f.movil, "cliente", p["texto"])
        antes = len(buzon.chats[f.movil])
        res = await buzon.http.post("/secretaria/whatsapp", json={"cliente_id": f.cliente_id, "texto": p["texto"]})
        if res.status_code != 200:
            buzon.poner(f.movil, "secretaria", f"(no disponible en el simulador: {res.json().get('detail')})")
            return {"ok": False}
        d = res.json()
        ya = any(m["texto"] == d.get("respuesta") for m in buzon.chats[f.movil][antes:])
        if not ya and d.get("respuesta"):
            buzon.poner(f.movil, "secretaria", d.get("respuesta", ""), await buzon.foto(d.get("imagen", "")),
                        botones=d.get("botones"))
        if d.get("reenviar"):   # «recomendar»: el mensaje que reenvía, con la imagen neutra «Recomiéndame»
            buzon.poner(f.movil, "secretaria", d["reenviar"]["texto"], await buzon.foto(d["reenviar"].get("imagen", "")))
        return {"ok": True, "voz": d.get("voz", "")}

    @r.post("/ordenes-voz")
    async def ordenes_voz(p: dict):
        """El botón flotante 🎙️ «Darle órdenes a mi secretaria»: nota de voz → ella le lee lo que entendió."""
        f = await lib.ficha(p["cliente_id"])
        if not f:
            raise HTTPException(404, "Cliente no registrado")
        buzon.poner(f.movil, "cliente", f"🎙️ (nota de voz) {p['texto']}")
        res = await buzon.http.post("/secretaria/ordenes-voz", json={"cliente_id": f.cliente_id, "texto": p["texto"]})
        d = res.json() if res.status_code == 200 else {"respuesta": f"(error: {res.text[:200]})"}
        buzon.poner(f.movil, "secretaria", f"🔊 (nota de voz) {d.get('respuesta', '')}", botones=d.get("botones"))
        return d

    @r.post("/vendedor/whatsapp")
    async def whatsapp_vendedor(p: dict):
        """El vendedor escribe desde su celular: «alta ...», «mi cuenta»."""
        buzon.poner(p["celular"], "cliente", p["texto"])
        res = await buzon.http.post("/secretaria/vendedor/whatsapp", json={"celular": p["celular"], "texto": p["texto"]})
        if "no está registrado como vendedor" in res.text:   # un número nuevo: el amigo recomendado se registra solo
            res = await buzon.http.post("/secretaria/nuevo/whatsapp", json={"celular": p["celular"], "texto": p["texto"]})
        buzon.poner(p["celular"], "secretaria", res.json().get("respuesta") or res.text)
        return {"ok": True}

    @r.post("/yape/aviso")
    async def aviso(p: dict):
        """Le llega a la EMPRESA el aviso de Yape ("Juan Guevara te envió un pago por S/ 75.90")."""
        texto = p.get("texto") or f"¡Yape! {p['nombre']} te envió un pago por S/ {float(p['monto']):.2f}"
        buzon.poner(EMPRESA, "yape", texto)
        res = await buzon.http.post("/secretaria/yape/aviso", json={"texto": texto})
        return res.json()

    @r.post("/yape/captura")
    async def captura(p: dict):
        """El cliente manda la captura de su Yapeo (en la VPS la lee Gemini; aquí se escribe el monto)."""
        f = await lib.ficha(p["cliente_id"])
        if not f:
            raise HTTPException(404, "Cliente no registrado")
        monto = float(p["monto"])
        buzon.poner(f.movil, "cliente", f"🧾 [captura del Yape: S/ {monto:.2f}]")
        await lib.guardar_yapeo(Yapeo(monto, p.get("nombre") or f.nombre, normalizar(f.movil),
                                      p.get("operacion") or str(uuid.uuid4().int)[:8], ahora(), "captura"))
        hechos = await estado["conciliar"]()
        if not hechos:
            buzon.poner(f.movil, "secretaria", "Recibí su captura. En cuanto nos llegue el Yape le activo y le "
                                               "aviso por aquí.")
        return {"ok": True, "conciliados": len(hechos)}

    @r.post("/llamada")
    async def llamada(p: dict):
        """Una llamada entrante al número de la secretaria (sin voz: lo que pasaría, paso a paso)."""
        f = await lib.ficha(p["cliente_id"])
        if not f:
            raise HTTPException(404, "Cliente no registrado")
        numero = normalizar(p.get("numero", ""))
        nombre = " ".join((p.get("nombre") or "").split())
        dice = p.get("mensaje", "")
        segundos = int(p.get("segundos") or 60)
        guion: list[str] = []
        s = await minutos.saldo(lib, f, ahora())
        pase = es_pase_directo_por_numero(f, numero)
        if pase:
            guion.append(f"Pase directo ({pase.get('nombre')}): suena el celular del cliente. Sin IA, sin minutos.")
            await lib.registrar_llamada(LlamadaDia(f.cliente_id, ahora(), numero, "directo", nombre=pase.get("nombre", "")))
            await buzon.enviar("secretaria_directo", {"cliente_id": f.cliente_id, "numero": numero,
                                                      "nombre": pase.get("nombre", "")})
            return {"guion": guion}
        if s.agotado and not es_el_jefe(f, numero):
            por = "terminó su prueba gratis" if f.prueba_vencida(ahora()) else \
                "venció su mes" if f.pagado_hasta and ahora().date().isoformat() > f.pagado_hasta else "no le quedan minutos"
            guion.append(f"El cliente {por}: la llamada va al BUZÓN grabado (sin IA, sin minutos).")
            await lib.registrar_llamada(LlamadaDia(f.cliente_id, ahora(), numero, "buzon", nombre=nombre))
            return {"guion": guion}
        if es_el_jefe(f, numero):
            guion.append("Es el JEFE (llama desde su celular). En la VPS pide su clave y le toma órdenes por voz "
                         "(eso necesita Gemini; aquí use el WhatsApp del cliente).")
            cobrable = 0 if not f.configurada else segundos
            if not f.configurada:
                guion.append("Primera llamada: entra en MODO CONFIGURACIÓN (gratis).")
            saldo, cruzo = await minutos.registrar(lib, f, cobrable)
            await lib.registrar_llamada(LlamadaDia(f.cliente_id, ahora(), numero, "jefe", nombre="usted",
                                                   detalle="configuración" if not f.configurada else "órdenes",
                                                   segundos=minutos.a_cobrar(cobrable)))
            if not f.configurada:
                f.configurada = True
                await lib.guardar_ficha(f)
            return {"guion": guion}
        momento = ahora()
        if re.fullmatch(r"\d{1,2}:\d{2}", p.get("hora") or ""):   # el simulador elige a qué hora entra la llamada
            hh, mm = (int(x) for x in p["hora"].split(":"))
            momento = momento.replace(hour=min(hh, 23), minute=min(mm, 59))
        # sin el campo «hora» (pruebas automáticas) no se revisa el horario; vacío = hora real
        fuera = f.no_disponible(momento) if "hora" in p else ""
        if fuera:   # Héctor 16-dic 04:09: el buzón toma el recado y lo agenda igual; emergencias: timbre + WhatsApp
            from .ruteo import mensaje_buzon
            guion.append(("🌴 El cliente está DE VACACIONES" if fuera == "vacaciones" else
                          f"🕗 FUERA DE HORARIO (atiende de {configuracion.decir_horario(f)})")
                         + ": la llamada va al BUZÓN (sin IA, sin minutos).")
            guion.append(f"📼 «{mensaje_buzon(f, fuera)}»")
            detalle = []
            if p.get("cita"):
                from . import respuestas
                inicio = _datetime_real.fromisoformat(p["cita"]).replace(tzinfo=LIMA)
                cita, decir = await respuestas.pedir_cita(lib, buzon, f, nombre, numero, inicio, dice, ahora())
                guion.append(f"👤 (grabado) Pide cita/reunión para el {p['cita'].replace('T', ' ')} → se la "
                             f"{'agendo' if f.agendar == 'sola' else 'separo y se la consulto al cliente'}.")
                detalle.append(f"cita pedida en el buzón: {decir}")
                dice = ""
            if dice:
                guion.append(f"👤 (grabado) «{dice}»")
                if es_emergencia(dice, f.rubro):
                    from .emergencia import alertar
                    guion.append("🚨 EMERGENCIA en el buzón: le suena el celular al cliente y le llega el WhatsApp.")
                    await alertar(lib, buzon, f, nombre, numero, dice, ahora())
                    detalle.append(f"POSIBLE EMERGENCIA: «{dice}» (le avisé al instante)")
                else:
                    guion.append("📝 Recado anotado: va a su resumen de la noche.")
                    detalle.append(f"dejó en el buzón: {dice}")
            await lib.registrar_llamada(LlamadaDia(f.cliente_id, ahora(), numero, "buzon", nombre=nombre,
                                                   detalle="; ".join(detalle) or "colgó sin dejar mensaje",
                                                   urgente=bool(detalle and detalle[-1].startswith("POSIBLE"))))
            return {"guion": guion}
        from .tratamiento import saludo
        guion.append(f"🤖 «{saludo(f, 'Buenos días' if ahora().hour < 12 else 'Buenas tardes')} ¿Me dice su nombre, por favor?»")
        if not nombre:
            guion.append("No dio su nombre: la secretaria insiste y luego toma el mensaje igual.")
        elif len(nombre.split()) < 2:
            guion.append(f"👤 «{nombre}» → 🤖 «¿Y su apellido, por favor?» (sin apellido no entrega recados)")
        else:
            guion.append(f"👤 «{nombre}»")
        if f.aviso_del_dia:
            guion.append(f"🤖 Le da el aviso del día: «{f.aviso_del_dia}»")
        entregados = []
        if len(nombre.split()) >= 2 and f.activa("recados"):
            recs = await lib.recados_por_nombre(f.cliente_id, nombre)
            for x in recs:
                if x.clave and (p.get("clave") or "").strip().lower() != x.clave.lower():
                    guion.append("🤖 Hay un recado con clave: «¿Me confirma la palabra clave?» (no la dio: no se entrega)")
                    continue
                guion.append(f"🤖 Le entrega el recado: «{x.texto}»")
                await lib.marcar_entregado(x.id)
                entregados.append(x.texto)
        if len(nombre.split()) >= 2 and es_pase_directo_por_nombre(f, nombre):
            guion.append("Está en PASE DIRECTO por nombre: le pasa la llamada al cliente.")
        mensajes, urgente, detalle_extra = [], False, []
        if p.get("cita"):   # pide cita o reunión para esa hora
            from . import respuestas
            inicio = _datetime_real.fromisoformat(p["cita"]).replace(tzinfo=LIMA)
            cita, decir = await respuestas.pedir_cita(lib, buzon, f, nombre, numero, inicio, dice, ahora())
            guion.append(f"👤 Pide cita/reunión para el {p['cita'].replace('T', ' ')}")
            guion.append(f"🤖 «{decir}»")
            if cita:
                detalle_extra.append(f"cita {'por confirmar' if f.agendar != 'sola' else 'agendada'}: {decir}")
            dice = ""   # el motivo ya va con la cita
        if dice:
            guion.append(f"👤 «{dice}»")
            if es_emergencia(dice, f.rubro):
                urgente = True
                guion.append("🚨 Posible EMERGENCIA: se le AVISA al instante por WhatsApp con quién llama y qué dijo. "
                             "No se le pasa la llamada (el cliente decide si devuelve).")
                detalle_extra.append(f"POSIBLE EMERGENCIA: «{dice}» (le avisé al instante)")
                if not p.get("_ya_avisado"):
                    from .emergencia import alertar
                    await alertar(lib, buzon, f, nombre, numero, dice, ahora())
            else:
                urgente = bool(p.get("urgente"))
                quien = f.profesional or f.nombre
                quien = "al " + quien[3:] if quien.startswith("el ") else "a " + quien
                guion.append(f"🤖 «Muy bien, le paso su mensaje {quien}.»")
                m = {"nombre": nombre, "mensaje": dice, "urgente": urgente, "celular": numero}
                mensajes.append(m)
                if f.modo_aviso == "inmediato" or urgente:
                    from .aviso_voz import guion as guion_voz
                    await buzon.enviar("secretaria_urgente" if urgente else "secretaria_mensaje",
                                       {"cliente_id": f.cliente_id, "celular": f.movil, "celular_de_quien_llamo": numero,
                                        "texto": guion_voz(f, m, ahora()), **{k: v for k, v in m.items() if k != "celular"}})
        segundos = min(segundos, 240)   # tope de 4 minutos por llamada
        saldo, cruzo = await minutos.registrar(lib, f, segundos)
        partes = [f"recado entregado ({x})" for x in entregados] + [f"mensaje: {m['mensaje']}" for m in mensajes] \
            + detalle_extra
        await lib.registrar_llamada(LlamadaDia(f.cliente_id, ahora(), numero, "secretaria", nombre=nombre,
                                               detalle="; ".join(partes) or "colgó sin dejar mensaje",
                                               urgente=urgente, segundos=minutos.a_cobrar(segundos)))
        await buzon.enviar("secretaria_resumen", {"cliente_id": f.cliente_id, "nombre": nombre, "numero": numero,
                                                  "duracion_s": segundos, "recados_entregados": entregados,
                                                  "mensajes": mensajes, "minutos_quedan": saldo.queda_s // 60})
        from . import respuestas
        for m in mensajes:   # ¿dejó preguntas? → «Doctor, ¿qué le respondo a la señora X cuando llame?»
            if await respuestas.anotar(lib, buzon, f, nombre, numero, m["mensaje"], ahora()):
                guion.append("🤖 Su mensaje trae preguntas: le escribo al cliente «¿Qué le respondo cuando "
                             "vuelva a llamar?»")
        guion.append(f"Duró {_dur(segundos)}; se descontaron {_dur(minutos.a_cobrar(segundos))}. "
                     f"Le quedan {minutos.decir_tiempo(saldo.queda_s)}.")
        if cruzo:
            from .aviso_voz import vocativo
            await buzon.enviar("secretaria_minutos", {
                "cliente_id": f.cliente_id, "minutos_quedan": saldo.queda_s // 60,
                "texto": await minutos.mensaje_minutos_bajos(lib, f, saldo, vocativo(f))})
        return {"guion": guion}

    llamadas_voz: dict = {}

    @r.post("/conversa")
    async def conversa(p: dict):
        """Llamada entrante CON VOZ, turno por turno. Sin 'texto' contesta; con 'texto' responde lo que oyó."""
        import time
        from . import llamada_simulada as ls
        from .aviso_voz import vocativo
        from .tratamiento import saludo
        f = await lib.ficha(p["cliente_id"])
        if not f:
            raise HTTPException(404, "Cliente no registrado")
        quien = f.profesional or f.nombre
        con_quien = "con " + quien
        a_quien = "al " + quien[3:] if quien.startswith("el ") else "a " + quien
        texto = (p.get("texto") or "").strip()
        L = llamadas_voz.get(p.get("id") or "")

        async def colgar(L, despedida: str = ""):
            if despedida:
                L.dice_ella(despedida)
            L.terminada, L.paso = True, "fin"
            llamadas_voz.pop(L.id, None)
            res = await llamada({"cliente_id": f.cliente_id, "numero": L.numero, "nombre": L.nombre,
                                 "mensaje": " ".join(L.mensajes), "clave": L.clave, "urgente": L.urgente,
                                 "_ya_avisado": L.urgente, "segundos": max(1, int(time.monotonic() - L.inicio))})
            L.dialogo.append({"de": "sistema", "texto": res["guion"][-1]})

        if L is None:                                    # suena el teléfono: contesta
            numero = normalizar(p.get("numero", ""))
            L = ls.Llamada(f.cliente_id, numero, time.monotonic())
            L.id = uuid.uuid4().hex[:8]
            s = await minutos.saldo(lib, f, ahora())
            pase = es_pase_directo_por_numero(f, numero)
            if pase or (s.agotado and not es_el_jefe(f, numero)):
                if not pase:
                    L.dice_ella("Hola. En este momento no le puedo atender. Deje su mensaje después del tono.")
                res = await llamada({"cliente_id": f.cliente_id, "numero": numero, "segundos": 0})
                L.dialogo += [{"de": "sistema", "texto": g} for g in res["guion"]]
                L.terminada = True
                return {"id": L.id, "nuevo": L.dialogo, "terminada": True, "asistente": f.asistente}
            llamadas_voz[L.id] = L
            if es_el_jefe(f, numero):
                L.jefe = True
                if not f.configurada:
                    L.dialogo.append({"de": "sistema", "texto": "Primera llamada del jefe = CONFIGURACIÓN (gratis). "
                                                                "Úsela en el panel 3."})
                    llamadas_voz.pop(L.id, None)
                    L.terminada = True
                    return {"id": L.id, "nuevo": L.dialogo, "terminada": True, "asistente": f.asistente}
                if f.clave_jefe:
                    L.paso = "clave_jefe"
                    L.dice_ella(f"Hola, {vocativo(f, False)}. Para tomarle órdenes, dígame su clave, por favor.")
                else:
                    L.paso = "jefe"
                    L.dice_ella(f"Hola, {vocativo(f, False)}. Dígame, ¿qué órdenes me deja?")
            else:
                L.dice_ella(f"{saludo(f, 'Buenos días' if ahora().hour < 12 else 'Buenas tardes')} "
                            "¿Me dice su nombre, por favor?")
            return {"id": L.id, "nuevo": L.dialogo, "terminada": False, "asistente": f.asistente}

        desde = len(L.dialogo)
        L.dice_el(texto)

        async def tras_el_nombre(L):
            if es_pase_directo_por_nombre(f, L.nombre):
                return await colgar(L, f"Un momento, {L.nombre.split()[0]}, le paso {con_quien}.")
            recs = await lib.recados_por_nombre(f.cliente_id, L.nombre) if f.activa("recados") else []
            if any(x.clave for x in recs) and not L.clave and L.paso != "clave":
                L.paso = "clave"
                return L.dice_ella("Tengo un mensaje para usted. ¿Me confirma la palabra clave, por favor?")
            for x in recs:
                if x.clave and L.clave.strip().lower() != x.clave.lower():
                    L.dice_ella("Esa clave no coincide, así que no le puedo dar ese mensaje.")
                    continue
                L.dice_ella(f"{L.nombre.split()[0]}, le dejaron este recado: {x.texto}.")
            if f.aviso_del_dia:
                L.dice_ella(f.aviso_del_dia)
            L.paso = "motivo"
            L.dice_ella("¿Cuál es el motivo de su llamada?")

        if L.jefe:
            if L.paso == "clave_jefe":
                if ls._llano(texto).replace(" ", "") != ls._llano(f.clave_jefe).replace(" ", ""):
                    await colgar(L, "Esa clave no es correcta. Hasta luego.")
                else:
                    L.paso = "jefe"
                    L.dice_ella("Listo. ¿Qué órdenes me deja?")
            elif ls.es_despedida(texto):
                await colgar(L, "Perfecto, queda todo anotado. Hasta luego.")
            else:
                res = await buzon.http.post("/secretaria/whatsapp", json={"cliente_id": f.cliente_id, "texto": texto})
                resp = res.json().get("respuesta") if res.status_code == 200 else "No le entendí bien, ¿me lo repite?"
                L.dice_ella(f"{resp} ¿Algo más?")
        elif es_emergencia(texto, f.rubro) and not L.urgente:
            # Héctor 15-dic: no se pasa la llamada; se avisa al instante y el cliente decide.
            L.mensajes.append(texto)
            L.urgente = True
            from .emergencia import alertar
            await alertar(lib, buzon, f, L.nombre, L.numero, texto, ahora())
            if L.nombre:
                L.paso = "mas"
                L.dice_ella(f"Entiendo. Le aviso ahora mismo {a_quien} con su mensaje; si puede, le devuelve la "
                            "llamada. ¿Algo más?")
            else:
                L.paso = "nombre"
                L.dice_ella(f"Entiendo. Le aviso ahora mismo {a_quien} con su mensaje. ¿Me dice su nombre y "
                            "apellido, para que le devuelva la llamada?")
        elif L.paso == "nombre":
            n = ls.leer_nombre(texto)
            if not n:
                L.dice_ella("Disculpe, no le entendí. ¿Me dice su nombre, por favor?")
            elif len(n.split()) < 2:
                L.nombre, L.paso = n, "apellido"
                L.dice_ella(f"Gracias, {n}. ¿Y su apellido, por favor?")
            else:
                L.nombre, L.paso = n, "confirmar"
                L.dice_ella(ls.confirmar(n))
        elif L.paso == "apellido":
            ap = ls.leer_nombre(texto)
            L.nombre, L.paso = f"{L.nombre} {ap}".strip(), "confirmar"
            L.dice_ella(ls.confirmar(L.nombre))
        elif L.paso == "confirmar":
            # Héctor 15-dic 17:08: siempre se confirma el nombre; si corrige, se repite hasta que diga sí.
            r = ls.si_o_no(texto)
            otro = ls.leer_nombre(re.sub(r"(?i)^\s*no[,.]?\s*(es\s+|soy\s+|me llamo\s+)?", "", texto))
            if r is True:
                L.dice_ella("Excelente.")
                await tras_el_nombre(L)
            elif len(otro.split()) >= 2 and ls._llano(otro) not in ("es correcto", "esta mal"):
                L.nombre = otro
                L.dice_ella(f"Lo corrijo: su nombre completo es {otro}. ¿Me lo confirma, por favor?")
            else:
                L.paso = "nombre"
                L.dice_ella("Disculpe. ¿Me dice su nombre y apellido otra vez, por favor?")
        elif L.paso == "clave":
            L.clave = texto.strip(" .")
            await tras_el_nombre(L)
        elif L.paso == "motivo":
            if ls.es_despedida(texto):
                await colgar(L, "Muy bien. Gracias por llamar, que tenga buen día.")
            else:
                L.mensajes.append(texto)
                L.paso = "mas"
                L.dice_ella(f"Muy bien, le paso su mensaje {a_quien}. ¿Algo más en que le pueda ayudar?")
        elif L.paso == "mas":
            if ls.es_despedida(texto):
                await colgar(L, f"Gracias por llamar, {L.nombre.split()[0] if L.nombre else ''}. Que tenga buen día.")
            else:
                L.mensajes.append(texto)
                L.dice_ella("Anotado. ¿Algo más?")
        return {"id": L.id, "nuevo": L.dialogo[desde:], "terminada": L.terminada, "asistente": f.asistente}

    @r.post("/conversa/colgar")
    async def conversa_colgar(p: dict):
        """Quien llama cuelga a media conversación: se registra igual."""
        L = llamadas_voz.get(p.get("id") or "")
        if not L:
            return {"nuevo": []}
        f = await lib.ficha(L.cliente_id)
        desde = len(L.dialogo)
        import time
        llamadas_voz.pop(L.id, None)
        if L.jefe:
            L.nombre = ""
        res = await llamada({"cliente_id": f.cliente_id, "numero": L.numero, "nombre": L.nombre,
                             "mensaje": " ".join(L.mensajes), "clave": L.clave, "urgente": L.urgente,
                             "_ya_avisado": L.urgente, "segundos": max(1, int(time.monotonic() - L.inicio))})
        L.dialogo.append({"de": "sistema", "texto": "Colgó. " + res["guion"][-1]})
        return {"nuevo": L.dialogo[desde:], "terminada": True}

    conversaciones: dict = {}

    @r.post("/configurar")
    async def configurar(p: dict):
        """Llamada de configuración por voz (gratis). Sin 'texto' empieza; con 'texto' responde un paso."""
        from . import config_simulada as cs
        f = await lib.ficha(p["cliente_id"])
        if not f:
            raise HTTPException(404, "Cliente no registrado")
        texto = (p.get("texto") or "").strip()
        if not texto or f.cliente_id not in conversaciones:
            conversaciones[f.cliente_id] = c = cs.empezar(f)
            desde = 0
        else:
            c = conversaciones[f.cliente_id]
            desde = len(c.dialogo)
            cs.responder(c, f, texto)
            if c.orden:   # indicación del jefe al final de la configuración: la misma lógica que por WhatsApp
                await lib.guardar_ficha(f)
                res = await buzon.http.post("/secretaria/whatsapp", json={"cliente_id": f.cliente_id, "texto": c.orden})
                resp = (res.json().get("respuesta") if res.status_code == 200 else "") or "No le entendí bien, ¿me lo repite?"
                c.dice("secretaria", f"{resp} ¿Algo más o damos por terminada la configuración?")
                f = await lib.ficha(f.cliente_id)
        await lib.guardar_ficha(f)
        if c.terminada and not p.get("_avisado"):
            from .configuracion import resumen as resumen_config
            await lib.registrar_llamada(LlamadaDia(f.cliente_id, ahora(), normalizar(f.movil), "jefe", nombre="usted",
                                                   detalle="configuró su secretaria por voz", segundos=0))
            await buzon.enviar("secretaria_configurada", {"cliente_id": f.cliente_id, "texto": resumen_config(f)})
            conversaciones.pop(f.cliente_id, None)
        return {"nuevo": c.dialogo[desde:], "dialogo": c.dialogo, "terminada": c.terminada, "paso": c.paso,
                "asistente": f.asistente}

    @r.post("/oir")
    async def oir(req: Request):
        """El 🎙️ del simulador: el navegador graba (webm/ogg/mp4) y aquí se transcribe con faster-whisper."""
        from starlette.concurrency import run_in_threadpool
        audio = await req.body()
        if not audio or len(audio) > 3_000_000:
            raise HTTPException(413, "Audio vacío o muy largo")
        import time
        t0 = time.monotonic()
        try:
            texto = await run_in_threadpool(transcribir, audio)
        except ImportError:
            raise HTTPException(503, "Este servidor no tiene el oído instalado")
        except Exception as e:
            logger.exception(f"Simulador /oir: no pude transcribir {len(audio)} bytes "
                             f"({req.headers.get('content-type')}): {e}")
            raise HTTPException(500, "No pude leer el audio")
        logger.info(f"Simulador /oir: {len(audio)} bytes {req.headers.get('content-type')} → "
                    f"{texto!r} en {time.monotonic() - t0:.1f} s")
        return {"texto": texto}

    @r.post("/reiniciar")
    async def reiniciar():
        lib.__init__()
        conversaciones.clear()
        llamadas_voz.clear()
        buzon.chats.clear()
        buzon.imagenes.clear()
        enviados.clear()
        _ADELANTO[0] = timedelta(0)
        return {"ok": True}

    app.include_router(r)

    @app.on_event("startup")
    async def precargar_oido():
        """Carga el modelo de voz al arrancar (si no, la primera frase tarda ~40 s)."""
        import importlib.util
        import threading
        if importlib.util.find_spec("faster_whisper"):
            threading.Thread(target=lambda: transcribir(b""), daemon=True).start()
    return app


def _proteger(app: FastAPI):
    """Si se publica en la VPS: pide usuario y clave (SIMULADOR_CLAVE) para que nadie más lo use."""
    import hmac
    import os
    clave = os.getenv("SIMULADOR_CLAVE", "")
    if not clave:
        return
    from fastapi import Request
    from fastapi.responses import Response

    @app.middleware("http")
    async def pedir_clave(req: Request, siguiente):
        dato = req.headers.get("authorization", "")
        ok = False
        if dato.lower().startswith("basic "):
            try:
                _usuario, _, dada = base64.b64decode(dato[6:]).decode().partition(":")
                ok = hmac.compare_digest(dada, clave)
            except Exception:
                ok = False
        if not ok:
            return Response("Clave requerida", 401, {"WWW-Authenticate": 'Basic realm="Simulador Secretaria VIP"'})
        return await siguiente(req)


def _qr_de_ejemplo():
    """El simulador SIEMPRE usa un QR de muestra (dice SIMULADOR): nadie debe yapear de verdad aquí."""
    from . import cobro
    cobro.YAPE_QR_TEXTO = "SIMULADOR SECRETARIA VIP - NO PAGAR"
    cobro.YAPE_QR = ""
    cobro.YAPE_NUMERO = "900000000"


def main():
    import uvicorn
    _qr_de_ejemplo()
    import os
    # En la VPS escucha solo dentro (127.0.0.1) y se publica por el proxy con HTTPS y clave.
    uvicorn.run(crear_app(), host=os.getenv("SIMULADOR_HOST", "127.0.0.1"), port=int(os.getenv("SIMULADOR_PUERTO", "8095")))


if __name__ == "__main__":
    main()
