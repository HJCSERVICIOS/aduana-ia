"""La demo EN VIVO del vendedor (Héctor 25-dic): «Doctor, llame y diga que quiere una cita».

El vendedor pone el nombre y la profesión del cliente en SU celular y, por 20 minutos, existe una secretaria
de mentira con ese nombre. Contesta de cuatro maneras:

  1. En la pantalla del vendedor: el cliente habla (o escribe) y ella le contesta en voz alta. Al colgar,
     aparece el WhatsApp que él habría recibido.
  2. Un paciente le escribe: pide cita, responde con números y queda confirmada (paciente_whatsapp.py).
  3. El WhatsApp del cliente: le escribe órdenes («si llama Carmen Suárez, dígale que…») y ella responde.
     Es el MISMO código que atiende a los clientes (api.py), con una libreta aparte.
  4. De verdad, cuando la central tenga número: si el cliente llama desde el celular que se anotó, contesta la
     secretaria de siempre (Gemini Live, llamada.py) con su nombre, y el WhatsApp le llega a su celular.

Nada de esto toca datos reales: cada demo tiene su propia libreta en memoria y se borra sola. A un celular
solo se le escribe si ANTES llamó o escribió desde él (nadie puede usar la demo para mandar mensajes a otros).
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import httpx
from fastapi import FastAPI

from . import agenda
from . import llamada_simulada as ls
from .aviso_voz import vocativo
from .emergencia import es_emergencia
from .libreta import LIMA, LibretaMemoria
from .minutos import decir_tiempo
from .modelos import DIAS, Ficha, LlamadaDia, una_cita
from .paciente_whatsapp import Conversacion, demo, dos_horas, elegir_hora
from .paciente_whatsapp import responder as responder_paciente
from .tratamiento import a_quien, armar_profesional, saludo

DURA = timedelta(minutes=20)
MAX_DEMOS = 200                 # en todo el servidor; al pasarse se va la más vieja
DEMOS_POR_VENDEDOR = 40         # al día
MAX_TURNOS = 120                # frases por demo, entre llamada y WhatsApp
MAX_LLAMADAS_REALES = 3         # las de verdad cuestan minutos
PREFIJO = "demo-"
PACIENTE = "Juan García"                 # el del guion
NUMERO_DE_QUIEN_LLAMA = "900000000"    # el que "llama" en la pantalla; no se le manda nada

_QUIERE_CITA = re.compile(r"\b(citas?|consulta|reunion|reunirme|sesion|turno|agendar|agendame|separar|"
                          r"me atienda|visita)\b")
_PIDE_PRECIO = re.compile(r"\b(cuanto (cuesta|cobra|vale|sale|esta)|precios?|tarifa|costo|honorarios)\b")
_QUIEN_ERES = re.compile(r"\b(eres|es usted|usted es|hablo con|quien habla)\b.*\b(robot|maquina|ia|inteligencia|"
                         r"grabacion|persona|quien)\b|\bquien (habla|eres|es usted)\b")
_SE_PRESENTA = re.compile(r"(?i)\b(?:soy|me llamo|mi nombre es|le habla|habla)\s+(.+?)"
                          r"(?=\s+(?:y|quiero|quisiera|para|necesito|deseo|llamo|llamaba|de parte)\b|[,.;]|$)")
# Lo que no se enseña en la demo porque necesita una cuenta de verdad (o sale a internet).
_SOLO_CON_CUENTA = re.compile(r"\b(pagar|pago|yape|qr|plan|recarg\w*|ilimitado|google|web|https?|www|calendario|"
                              r"configura\w*|desafili\w*|recom\w*)\b")


class Correo:
    """Hace de WhatsApp: guarda en la demo lo que la secretaria le manda a su jefe."""

    def __init__(self, demo: "Demo"):
        self.demo = demo
        self.reales = None      # los avisos de verdad: solo después de que ese celular llamó o escribió

    async def enviar(self, evento: str, datos: dict):
        texto = datos.get("texto", "")
        if evento == "secretaria_resumen":
            partes = [f"📅 Pidió {c}" for c in datos.get("citas", [])]
            partes += [f"💬 «{m.get('resumen') or m.get('mensaje')}»" for m in datos.get("mensajes", [])]
            partes += [f"✅ Le di su recado: {x}" for x in datos.get("recados_entregados", [])]
            texto = (f"📞 Lo llamó *{datos.get('nombre') or 'alguien que no dijo su nombre'}* "
                     f"({decir_tiempo(int(datos.get('duracion_s', 0)))}).\n"
                     + ("\n".join(partes) or "No dejó mensaje."))
        elif evento == "secretaria_cita":
            cuando = agenda.decir_hora(datetime.fromisoformat(datos["inicio"]))
            texto = f"📅 *{datos.get('nombre')}* sacó cita para el {cuando}. Motivo: {datos.get('motivo')}."
        elif evento == "secretaria_emergencia":
            texto = (f"🚨 *EMERGENCIA*. Llama {datos.get('nombre') or 'alguien'}: «{datos.get('motivo', '')}». "
                     "Le aviso al instante para que usted decida si le devuelve la llamada.")
        elif evento in ("secretaria_mensaje", "secretaria_urgente"):
            texto = texto or f"📩 {datos.get('nombre')}: «{datos.get('mensaje')}»"
        # Los avisos de minutos y el mensaje a quien llamó no van: la respuesta en el chat ya lo cuenta.
        if not texto or evento in ("secretaria_minutos", "secretaria_aviso_whatsapp"):
            return
        self.demo.poner("secretaria", texto, datos.get("botones"))
        if self.reales is not None:
            await self.reales.enviar("secretaria_demo", {"celular": self.demo.celular, "texto": texto})


@dataclass
class LlamadaDemo(ls.Llamada):
    citas: list[str] = field(default_factory=list)
    entregados: list[str] = field(default_factory=list)
    horas: list[datetime] = field(default_factory=list)      # las que se le ofrecieron
    motivo: str = ""                                          # lo que dijo antes de dar su nombre


@dataclass
class Demo:
    id: str
    vendedor: str
    ficha: Ficha
    celular: str
    vence: datetime
    libreta: LibretaMemoria = field(init=False)
    avisos: Correo = field(init=False)
    chat: list[dict] = field(default_factory=list)
    paciente: list[dict] = field(default_factory=list)      # el otro chat: un paciente le escribe
    _charla: Conversacion | None = None
    llamada: LlamadaDemo | None = None
    turnos: int = 0
    llamadas_reales: int = 0
    _estado: dict = field(default_factory=dict)
    _http: httpx.AsyncClient | None = None

    def __post_init__(self):
        self.libreta = LibretaMemoria([self.ficha])
        self.avisos = Correo(self)

    def poner(self, de: str, texto: str, botones: list | None = None):
        self.chat.append({"n": len(self.chat) + 1, "de": de, "texto": texto, "botones": botones or [],
                          "hora": datetime.now(LIMA).strftime("%H:%M")})

    # ---------- el WhatsApp ----------
    async def escribir(self, texto: str) -> str:
        """Lo que el cliente le escribe a su secretaria. Responde el código de siempre, con esta libreta."""
        self.poner("jefe", texto)
        t, trato = ls._llano(texto), vocativo(self.ficha)
        if re.fullmatch(r"(hola|alo|buen[oa]s?( dias| tardes| noches)?|hola buen[oa]s?( dias| tardes| noches)?)", t):
            respuesta = (f"¡Hola, {trato[:1].lower() + trato[1:]}! Soy su secretaria personal. ¿Qué necesita que haga? Puedo dar "
                         "sus recados cuando llamen, recordarle sus pendientes y decirle quién llamó.")
        elif re.fullmatch(r"(muchas )?gracias.*", t):
            respuesta = f"Para servirle, {trato[:1].lower() + trato[1:]}."
        elif re.search(r"\bquien eres\b|\beres (un |una )?(robot|ia|maquina|persona)\b", t):
            respuesta = ("Soy una secretaria virtual: contesto las llamadas que usted no puede atender y le escribo por "
                         "aquí apenas cuelgan.")
        elif _SOLO_CON_CUENTA.search(t):
            respuesta = ("Eso funciona con su cuenta ya activa. En esta demostración puede dejarme recados, pedirme que "
                         "le recuerde algo o preguntarme quién llamó.")
        else:
            respuesta = await self._motor("agenda" if re.fullmatch(r"(cual es )?mi agenda( de hoy)?|que tengo hoy", t) else texto)
        if respuesta:
            self.poner("secretaria", respuesta)
        return respuesta

    async def _motor(self, texto: str) -> str:
        if self._http is None:
            from .api import crear_router
            self._estado.update(libreta=self.libreta, avisos=self.avisos)
            app = FastAPI()
            app.include_router(crear_router(self._estado, lambda _t: None, lambda _r: None))
            self._http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                                           base_url="http://demo", timeout=30)
        r = await self._http.post("/secretaria/whatsapp", json={"cliente_id": self.ficha.cliente_id, "texto": texto})
        if r.status_code == 200:
            return r.json().get("respuesta", "")
        # Sin IA configurada, o Gemini no contestó: responde con un ejemplo de lo que sí entiende.
        return ("No le entendí bien. Pruebe con: «si llama Carmen Suárez, dile que la espero el martes a las 4», "
                "«recuérdame llamar a Juan Pérez mañana a las 10» o «¿quién llamó hoy?».")

    # ---------- un paciente le escribe ----------
    async def paciente_escribe(self, texto: str):
        """El chat del OTRO lado: el paciente pide cita y se la da con números (paciente_whatsapp.py)."""
        ahora = datetime.now(LIMA)
        self.paciente.append({"de": "jefe", "texto": texto, "hora": f"{ahora:%H:%M}"})
        nueva = self._charla is None or self._charla.paso == "fin"
        if nueva:
            self._charla = Conversacion(self.ficha.cliente_id, ahora, nombre=PACIENTE)
        r = await responder_paciente(self.libreta, self.avisos, demo(self.ficha), self._charla, texto,
                                     NUMERO_DE_QUIEN_LLAMA, ahora, empieza=nueva)
        self.paciente.append({"de": "secretaria", "texto": r, "hora": f"{ahora:%H:%M}"})

    # ---------- la llamada en la pantalla ----------
    async def llamar(self) -> LlamadaDemo:
        ahora = datetime.now(LIMA)
        self.llamada = L = LlamadaDemo(self.ficha.cliente_id, NUMERO_DE_QUIEN_LLAMA, ahora.timestamp())
        L.dice_ella(f"{saludo(self.ficha, _momento(ahora))} ¿Me dice su nombre, por favor?")
        return L

    async def decir(self, texto: str) -> list[dict]:
        L = self.llamada
        if L is None or L.terminada:
            raise ValueError("La llamada ya terminó. Toque «Llamar» otra vez.")
        desde = len(L.dialogo)
        L.dice_el(texto)
        await self._turno(L, texto)
        return L.dialogo[desde:]

    async def _turno(self, L: LlamadaDemo, texto: str):
        t, jefe = ls._llano(texto), a_quien(self.ficha.profesional)
        if es_emergencia(texto, self.ficha.rubro) and not L.urgente:
            L.urgente = True
            L.mensajes.append(texto)
            await self.avisos.enviar("secretaria_emergencia", {"nombre": L.nombre, "motivo": texto})
            L.paso = "mas" if L.nombre else "nombre"
            L.dice_ella(f"Entiendo, le aviso ahora mismo {jefe}. "
                        + ("¿Algo más?" if L.nombre else "¿Me dice su nombre y apellido?"))
        elif _QUIEN_ERES.search(t):
            L.dice_ella(f"{saludo(self.ficha, 'Sí')} " + ("¿Me dice su nombre, por favor?" if L.paso in (
                "nombre", "apellido") else "¿En qué le puedo ayudar?"))
        elif L.paso == "nombre":
            self._oir_nombre(L, texto)
        elif L.paso == "apellido":
            L.nombre, L.paso = f"{L.nombre} {ls.leer_nombre(texto)}".strip(), "confirmar"
            L.dice_ella(ls.confirmar(L.nombre))
        elif L.paso == "confirmar":
            r = ls.si_o_no(texto)
            otro = ls.leer_nombre(re.sub(r"(?i)^\s*no[,.]?\s*(es\s+|soy\s+|me llamo\s+)?", "", texto))
            if r is True:
                await self._ya_identificado(L)
            elif len(otro.split()) >= 2:
                L.nombre = otro
                L.dice_ella(ls.confirmar(otro))
            else:
                L.paso = "nombre"
                L.dice_ella("Disculpe. ¿Me dice su nombre y apellido otra vez, por favor?")
        elif L.paso == "hora":
            await self._oir_hora(L, texto)
        elif ls.es_despedida(texto):
            await self.colgar(f"Gracias por llamar, {L.nombre.split()[0]}. Que tenga buen día.")
        else:
            await self._motivo(L, texto)

    def _oir_nombre(self, L: LlamadaDemo, texto: str):
        m = _SE_PRESENTA.search(texto)
        t = ls._llano(texto)
        pide = bool(_QUIERE_CITA.search(t) or _PIDE_PRECIO.search(t) or "?" in texto)
        nombre = ls.leer_nombre(m.group(1)) if m else "" if pide or len(t.split()) > 6 else ls.leer_nombre(texto)
        if pide or (not nombre and len(t.split()) > 6):
            L.motivo = texto          # «quiero una cita»: primero su nombre y luego se retoma
        if len(nombre.split()) >= 2:
            L.nombre, L.paso = nombre, "confirmar"
            L.dice_ella(ls.confirmar(nombre))
        elif nombre:
            L.nombre, L.paso = nombre, "apellido"
            L.dice_ella(f"Gracias, {nombre}. ¿Y su apellido, por favor?")
        elif L.motivo:
            L.dice_ella("Con mucho gusto le ayudo. ¿Me dice primero su nombre y apellido, por favor?")
        else:
            L.dice_ella("Disculpe, no le entendí. ¿Me dice su nombre, por favor?")

    async def _ya_identificado(self, L: LlamadaDemo):
        L.paso = "motivo"
        for x in await self.libreta.recados_por_nombre(self.ficha.cliente_id, L.nombre):
            L.dice_ella(f"{L.nombre.split()[0]}, le dejaron este recado: {x.texto}.")
            await self.libreta.marcar_entregado(x.id)
            L.entregados.append(x.texto)
        if self.ficha.aviso_del_dia:
            L.dice_ella(self.ficha.aviso_del_dia)
        if L.motivo:
            await self._motivo(L, L.motivo)
        elif L.entregados:
            L.dice_ella("¿Desea que le diga algo más de su parte?")
        else:
            L.dice_ella("¿En qué le puedo ayudar?")

    async def _motivo(self, L: LlamadaDemo, texto: str):
        t, jefe = ls._llano(texto), a_quien(self.ficha.profesional)
        if _PIDE_PRECIO.search(t):
            L.mensajes.append(texto)
            L.paso = "mas"
            L.dice_ella(f"Ese dato no lo tengo confirmado, así que no se lo voy a inventar. Se lo pregunto {jefe} y le "
                        "respondemos. ¿Algo más en que le pueda ayudar?")
        elif _QUIERE_CITA.search(t) and not L.citas:
            ahora = datetime.now(LIMA)
            L.horas = dos_horas(await agenda.horarios_libres(self.libreta, self.ficha, ahora, maximo=60), texto,
                                ahora.date())
            L.motivo, L.paso = texto, "hora"
            L.dice_ella(f"Claro que sí. Para {una_cita(self.ficha)} tengo libre el "
                        + " o el ".join(agenda.decir_hora(h) for h in L.horas) + ". ¿Cuál le conviene?")
        else:
            L.mensajes.append(texto)
            L.paso = "mas"
            L.dice_ella(f"Muy bien, le paso su mensaje {jefe}. ¿Algo más en que le pueda ayudar?")

    async def _oir_hora(self, L: LlamadaDemo, texto: str):
        elegida = elegir_hora(texto, L.horas)
        L.paso = "mas"
        if elegida is None:      # quiere otra hora: no se inventa que está libre
            L.mensajes.append(f"Pide {una_cita(self.ficha)}. Prefiere: {texto}")
            L.dice_ella("Anoto su preferencia y se la consulto para confirmarle. ¿Algo más?")
            return
        from .respuestas import pedir_cita
        cita, decir = await pedir_cita(self.libreta, self.avisos, self.ficha, L.nombre, L.numero, elegida, "",
                                       datetime.now(LIMA))
        if cita:
            L.citas.append(f"{una_cita(self.ficha)} para el {agenda.decir_hora(cita.inicio)}")
        L.dice_ella(f"{decir} ¿Algo más?")

    async def colgar(self, despedida: str = ""):
        """Igual que al terminar una llamada real: queda en su registro y le llega el WhatsApp."""
        L = self.llamada
        if L is None or L.terminada:
            return
        if despedida:
            L.dice_ella(despedida)
        L.terminada = True
        ahora = datetime.now(LIMA)
        dura = max(1, int(ahora.timestamp() - L.inicio))
        detalle = [*L.citas, *(f"mensaje: {m}" for m in L.mensajes)]
        await self.libreta.registrar_llamada(LlamadaDia(
            self.ficha.cliente_id, ahora, L.numero, "secretaria", nombre=L.nombre,
            detalle="; ".join(detalle) or "colgó sin dejar mensaje", urgente=L.urgente, segundos=dura))
        await self.avisos.enviar("secretaria_resumen", {
            "nombre": L.nombre, "duracion_s": dura, "citas": L.citas, "recados_entregados": L.entregados,
            "mensajes": [{"mensaje": m} for m in L.mensajes]})
        if not L.urgente:                # si dejó una pregunta: «¿qué le respondo cuando vuelva a llamar?»
            from .respuestas import anotar
            for m in L.mensajes:
                await anotar(self.libreta, self.avisos, self.ficha, L.nombre, L.numero, m, ahora)


def _momento(ahora: datetime) -> str:
    return "Buenos días" if ahora.hour < 12 else "Buenas tardes" if ahora.hour < 19 else "Buenas noches"


class Demos:
    """Las demos que están corriendo ahora. Solo en memoria."""

    def __init__(self):
        self._todas: dict[str, Demo] = {}
        self._hechas: dict[str, list[datetime]] = {}

    def _limpiar(self, ahora: datetime):
        for k in [k for k, d in self._todas.items() if d.vence <= ahora]:
            del self._todas[k]
        while len(self._todas) >= MAX_DEMOS:
            del self._todas[next(iter(self._todas))]

    def crear(self, vendedor: str, *, nombre: str, rubro: str, tratamiento: str, genero: str, celular: str = "") -> Demo:
        ahora = datetime.now(LIMA)
        hechas = [t for t in self._hechas.get(vendedor, []) if ahora - t < timedelta(days=1)]
        if len(hechas) >= DEMOS_POR_VENDEDOR:
            raise ValueError("Ya hizo muchas demostraciones hoy. Mañana puede seguir.")
        self._hechas[vendedor] = hechas + [ahora]
        self._limpiar(ahora)
        for k in [k for k, d in self._todas.items() if d.vendedor == vendedor or (celular and d.celular == celular)]:
            del self._todas[k]             # una a la vez por vendedor y por celular
        clave = secrets.token_hex(8)
        ficha = Ficha(cliente_id=PREFIJO + clave, negocio=nombre, nombre=nombre, rubro=rubro, genero=genero,
                      tratamiento=tratamiento, profesional=armar_profesional(tratamiento, nombre, genero),
                      plan="vip_75", configurada=True, nombre_asistente="Laura",
                      direccion="Av. Ejemplo 123, Lima", transferir="nadie",
                      horario={d: ["09:00-13:00", "15:00-18:00"] for d in DIAS[:6]},
                      horario_atencion="00:00-23:59")      # la demo contesta a cualquier hora
        self._todas[clave] = d = Demo(clave, vendedor, ficha, celular, ahora + DURA)
        return d

    def de_vendedor(self, clave: str, vendedor: str) -> Demo | None:
        d = self._todas.get(clave)
        return d if d and d.vendedor == vendedor and d.vence > datetime.now(LIMA) else None

    def de_ficha(self, cliente_id: str) -> Demo | None:
        return self._todas.get(cliente_id.removeprefix(PREFIJO)) if cliente_id.startswith(PREFIJO) else None

    def de_celular(self, celular: str) -> Demo | None:
        ahora = datetime.now(LIMA)
        return next((d for d in self._todas.values() if celular and d.celular == celular and d.vence > ahora), None)

    def entra_llamada(self, numero: str, avisos) -> str:
        """El portero pregunta: ¿quien llama está en una demo? Devuelve su ficha, o '' si no."""
        d = self.de_celular(numero)
        if d is None or d.llamadas_reales >= MAX_LLAMADAS_REALES:
            return ""
        d.llamadas_reales += 1
        d.avisos.reales = avisos        # llamó desde ese celular: ahí mismo se le puede escribir
        return d.ficha.cliente_id

    async def entra_whatsapp(self, celular: str, texto: str, avisos) -> str | None:
        d = self.de_celular(celular)
        if d is None or d.turnos >= MAX_TURNOS:
            return None
        d.turnos += 1
        d.avisos.reales = avisos
        return await d.escribir(texto[:500])


demos = Demos()
