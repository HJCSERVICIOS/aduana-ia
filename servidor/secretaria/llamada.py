"""Una llamada atendida por la Secretaria VIP (pipecat + Gemini Live).

Misma forma que app/llamada.py (Aduana): una "ranura" espera una llamada, la
atiende y vuelve a empezar. Se registra en Asterisk como la extensión
"secretaria" (no "bot"), así Asterisk sabe a quién mandarle cada llamada.

ESQUELETO: la lógica (recados, agenda, minutos) está en módulos probados; esta
parte de voz se prueba con una llamada real cuando la troncal esté activa.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import datetime

from loguru import logger
from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.frames.frames import EndFrame, Frame, LLMMessagesAppendFrame, TranscriptionFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair
from pipecat.services.llm_service import FunctionCallParams
from pipecat.transports.sip.connection import SIPConnection
from pipecat.transports.sip.transport import SIPParams, SIPTransport
from pipecat.workers.runner import WorkerRunner

from pipecat.services.google.gemini_live.llm import ContextWindowCompressionParams

from app.gemini_perezoso import GeminiPerezoso as GeminiLiveLLMService
from app.almacen import normalizar
from app.avisos import Avisos
from app.config import Config
from app.llamada import REINICIO_SIN_LLAMADAS_S

from . import agenda, aviso_voz, bloqueos, configuracion, legal, minutos
from .demo_viva import demos
from .emergencia import es_emergencia
from .libreta import LIMA, clave_correcta, nombre_completo, palabras_de_nombre
from .asistente import voz_piper
from .modelos import Ficha, LlamadaDia
from .ordenes import TIPOS, Orden, aplicar, es_pase_directo_por_nombre
from .prompts import contexto_inicial, instrucciones, instrucciones_jefe, recado_para_entregar
from .resumen import agenda_de_hoy, resumen_del_dia
from .ruteo import es_el_jefe

AVISO_ANTES_DEL_CORTE_S = 10
MAX_NOMBRES = 3        # nombres distintos por llamada (corregirse una vez es normal; probar diez, no)
MAX_FALLOS_CLAVE = 3   # claves malas por llamada
VOZ_SECRETARIA = "Aoede"  # voz femenina por defecto; la masculina está en asistente.py (Héctor 23:41)


class DetectorEmergencia(FrameProcessor):
    """Lee lo que dice quien llama (transcripción de Gemini) y dispara el desvío sin esperar a la IA."""

    def __init__(self, sesion: "SesionSecretaria"):
        super().__init__()
        self.sesion = sesion

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame):
            self.sesion.dicho.append(frame.text.strip())
            if es_emergencia(frame.text, getattr(self.sesion.ficha, 'rubro', '')):
                self.sesion._tarea(self.sesion.emergencia(frame.text))
        await self.push_frame(frame, direction)


FIN_CONFIG_S = 60   # tiempo para leer el resumen y despedirse antes de colgar


class SesionSecretaria:
    def __init__(self, cfg: Config, libreta, avisos: Avisos):
        self.cfg, self.libreta, self.avisos = cfg, libreta, avisos
        self.id = uuid.uuid4().hex[:12]
        self.ficha: Ficha | None = None
        self.numero = ""
        self.inicio = time.monotonic()
        self.entregados: list[str] = []
        self.citas: list[str] = []
        self.mensajes: list[dict] = []
        self.dicho: list[str] = []   # lo que dijo quien llama (transcripción), por si la IA no anota el mensaje
        self.transferida = False
        self.vuelta = False     # la llamada volvió: el profesional no contestó o marcó 2
        self.jefe = False
        self.jefe_verificado = False
        self.nombres_dados: set[str] = set()    # nombres que dijo quien llama (tope: ver h_identificar)
        self.fallos_clave = 0
        self.recados_vistos: set[str] = set()   # solo estos puede marcar como entregados
        self.nombre = ""        # quien llama, para el resumen diario
        self.urgente = False
        self.ordenes_jefe: list[str] = []
        self.en_emergencia = False
        self.configurando = False  # la llamada de configuración no se cobra (Héctor 15-dic 8:06)
        self.worker: PipelineWorker | None = None
        self.transport: SIPTransport | None = None
        self._tareas: set[asyncio.Task] = set()

    def _tarea(self, coro):
        t = asyncio.create_task(coro)
        self._tareas.add(t)
        t.add_done_callback(self._tareas.discard)

    async def decir_sistema(self, texto: str, responder: bool = True):
        if self.worker:
            await self.worker.queue_frame(
                LLMMessagesAppendFrame([{"role": "user", "content": f"[SISTEMA] {texto}"}], run_llm=responder))

    async def terminar(self, demora: float = 0.0):
        await asyncio.sleep(demora)
        if self.worker:
            await self.worker.queue_frame(EndFrame())

    # ---------- al entrar la llamada ----------
    async def preparar(self, cliente_id: str, numero: str, vuelta: str = ""):
        self.numero = numero
        demo = demos.de_ficha(cliente_id)
        if demo:     # demostración del vendedor: su propia libreta en memoria, nada llega a la base
            self.libreta, self.avisos = demo.libreta, demo.avisos
        self.ficha = await self.libreta.ficha(cliente_id)
        if not self.ficha:
            return
        if vuelta:   # se intentó pasar la llamada y el profesional no contestó (o marcó 2)
            from . import transferencia
            antes = transferencia.buscar(vuelta)
            if antes and antes["cliente_id"] == self.ficha.cliente_id:
                self.vuelta, self.nombre = True, antes.get("nombre", "")
                await self.decir_sistema(instrucciones(self.ficha), responder=False)
                await self.decir_sistema(
                    f"VUELVE LA LLAMADA de {self.nombre or 'quien llamó'}: intentaste pasarla y {self.ficha.profesional} "
                    "no pudo contestar. NO saludes de nuevo ni pidas el nombre: di en una frase que en este momento no "
                    f"pudo atender, y toma el mensaje con tomar_mensaje (motivo que dio: {antes.get('motivo') or 'no dijo'}). "
                    "No vuelvas a transferir.", responder=False)
                saldo = await minutos.saldo(self.libreta, self.ficha)
                self._tarea(self.corte(saldo.segundos_para_llamada()))
                return
        ahora = datetime.now(LIMA)
        if es_el_jefe(self.ficha, numero):
            self.jefe, self.nombre = True, self.ficha.profesional
            self.jefe_verificado = not self.ficha.clave_jefe
            await self.decir_sistema(instrucciones_jefe(self.ficha), responder=False)
            if not self.ficha.configurada:  # primera vez, o pidió «configurar» por WhatsApp
                self.configurando = True
                await self.decir_sistema(configuracion.instrucciones_configuracion(self.ficha), responder=False)
            await self.decir_sistema(f"Hoy es {agenda.decir_hora(ahora)} ({ahora.date().isoformat()}).", responder=False)
            self._tarea(self.corte(configuracion.MAX_SEGUNDOS if self.configurando else minutos.MAX_SEGUNDOS_LLAMADA))
            return
        await self.decir_sistema(instrucciones(self.ficha), responder=False)
        await self.decir_sistema(contexto_inicial(self.ficha, ahora, numero), responder=False)
        saldo = await minutos.saldo(self.libreta, self.ficha)
        self._tarea(self.corte(saldo.segundos_para_llamada()))

    async def corte(self, segundos: int):
        """La llamada no pasa del tope por llamada ni de lo que queda del plan."""
        await asyncio.sleep(max(20, segundos) - AVISO_ANTES_DEL_CORTE_S)
        if self.transferida:
            return
        await self.decir_sistema("Se acabó el tiempo. Ofrece tomar el mensaje en una frase, despídete y llama a colgar.")
        await asyncio.sleep(AVISO_ANTES_DEL_CORTE_S)
        if not self.transferida:
            await self.terminar()

    # ---------- herramientas ----------
    async def h_horarios(self, p: FunctionCallParams):
        libres = await agenda.horarios_libres(self.libreta, self.ficha, datetime.now(LIMA))
        await p.result_callback({"libres": [{"iso": t.isoformat(), "decir": agenda.decir_hora(t)} for t in libres]
                                 or "no hay horas libres esta semana; toma mensaje"})

    async def h_agendar(self, p: FunctionCallParams):
        a = p.arguments
        try:
            inicio = datetime.fromisoformat(a["inicio_iso"])
        except (KeyError, ValueError):
            await p.result_callback({"error": "hora inválida; usa una de ver_horarios_libres"})
            return
        if not self.ficha.activa("citas"):
            await p.result_callback({"error": "el cliente no agenda citas por teléfono; toma mensaje"})
            return
        from . import respuestas
        cita, decir = await respuestas.pedir_cita(
            self.libreta, self.avisos, self.ficha, self.nombre or a.get("nombre", ""),
            normalizar(a.get("celular", "") or self.numero), inicio, a.get("motivo", ""), datetime.now(LIMA))
        if not cita:
            await p.result_callback({"error": "esa hora ya no está libre; ofrece otra"})
            return
        self.citas.append(f"{agenda.decir_hora(cita.inicio)} · {cita.motivo}"
                          + ("" if self.ficha.agendar == "sola" else " (por confirmar)"))
        # Si el jefe pidió que se las consulte, queda separada y se le pregunta (respuestas.pedir_cita)
        await p.result_callback({"ok": True, "confirmar": agenda.decir_hora(cita.inicio), "dile": decir})

    async def h_mensaje(self, p: FunctionCallParams):
        a = p.arguments
        m = {"nombre": self.nombre or a.get("nombre", ""), "mensaje": a.get("mensaje", ""), "urgente": bool(a.get("urgente")),
             "celular": normalizar(a.get("celular", "") or self.numero), "empresa": a.get("empresa", ""),
             "motivo": a.get("motivo", ""), "resumen": a.get("resumen", "")}
        self.mensajes.append(m)
        if self.ficha.modo_aviso == "inmediato" or m["urgente"]:
            self._tarea(self.avisar_al_instante(m))
        self.nombre = self.nombre or m["nombre"]
        self.urgente = self.urgente or m["urgente"]
        await p.result_callback({"ok": True})

    async def h_identificar(self, p: FunctionCallParams):
        """Con nombre y apellido: recados para esa persona (llame del número que llame) y pase directo."""
        a = p.arguments
        nombre = (a.get("nombre_completo") or "").strip()
        if not nombre_completo(nombre):  # Héctor: siempre nombre y apellido completo
            await p.result_callback({"pide": "Pregunte su apellido: '¿Y su apellido, por favor?'"})
            return
        # Quien va diciendo nombres hasta que aparezca un recado ajeno se queda sin recados en esta llamada.
        self.nombres_dados.add(" ".join(sorted(palabras_de_nombre(nombre))))
        if len(self.nombres_dados) > MAX_NOMBRES or self.fallos_clave >= MAX_FALLOS_CLAVE:
            await p.result_callback({"nombre": nombre, "recados": "ninguno", "pase_directo": False,
                                     "aviso_del_dia": self.ficha.aviso_del_dia or ""})
            return
        self.nombre = nombre
        recados = await self.libreta.recados_por_nombre(self.ficha.cliente_id, nombre)
        recados += [r for r in await self.libreta.recados_para_numero(self.ficha.cliente_id, self.numero)
                    if r not in recados]
        con_clave = [r for r in recados if r.clave]
        respuesta_control = a.get("respuesta_control", "")
        if con_clave and not respuesta_control:
            await p.result_callback({"pide": "Hay un recado que necesita la palabra clave: '¿Me confirma la "
                                             "palabra clave que le dio el doctor?' y vuelve a llamar a "
                                             "identificar_persona con respuesta_control."})
            return
        listos = [r for r in recados if not r.clave or clave_correcta(respuesta_control, r.clave)]
        if con_clave and not any(r.clave for r in listos):
            self.fallos_clave += 1
        if not self.ficha.activa("recados"):
            listos = []
        self.recados_vistos |= {r.id for r in listos}
        await p.result_callback({
            "nombre": nombre,
            "recados": [recado_para_entregar(r) for r in listos] or "ninguno",
            "pase_directo": bool(es_pase_directo_por_nombre(self.ficha, nombre)),
            "aviso_del_dia": self.ficha.aviso_del_dia or "",
        })

    async def h_entregado(self, p: FunctionCallParams):
        id_ = p.arguments.get("id", "")
        r = await self.libreta.marcar_entregado(id_) if id_ in self.recados_vistos else None
        if r:
            self.entregados.append(r.texto)
        await p.result_callback({"ok": bool(r)})

    async def h_transferir(self, p: FunctionCallParams):
        """Transferencia CON AVISO (transferencia.py): WhatsApp + «marque 1»; si no contesta, vuelve aquí."""
        from . import transferencia
        directo = es_pase_directo_por_nombre(self.ficha, self.nombre) if self.nombre else None
        if self.vuelta:
            await p.result_callback({"error": "ya se intentó y no pudo contestar; toma el mensaje"})
            return
        if not self.ficha.movil or (self.ficha.transferir == "nadie" and not directo):
            await p.result_callback({"error": "este cliente no recibe transferencias; toma mensaje"})
            return
        motivo = " ".join(str(p.arguments.get("motivo") or "").split())[:160]
        datos = transferencia.registrar(self.id, self.ficha.cliente_id, self.nombre, motivo, self.numero)
        await p.result_callback({"estado": "transfiriendo", "dile": "Un momento, por favor, le comunico."})
        self.transferida = True
        self._tarea(self.avisos.enviar("secretaria_transferencia", {
            "cliente_id": self.ficha.cliente_id, "celular": self.ficha.movil, "nombre": self.nombre,
            "celular_de_quien_llamo": self.numero, "texto": transferencia.texto_whatsapp(self.ficha, datos)}))
        anuncio = asyncio.create_task(transferencia.grabar_anuncio(
            self.id, transferencia.frase_anuncio(self.ficha, datos), voz_piper(self.ficha)))
        await asyncio.sleep(1.5)            # que alcance a decir «le comunico»
        try:
            datos["anuncio"] = await asyncio.wait_for(anuncio, timeout=2)
        except asyncio.TimeoutError:
            pass                            # sin nombre en voz: va el audio fijo
        error = await self.transport.sip_refer({
            "toEndPoint": f"sip:avisar-{self.id}@127.0.0.1",
            "sipHeaders": {"X-Aduana-Origen": self.numero, "X-Aduana-Llamada": self.id},
        })
        if error:
            logger.error(f"[{self.id}] Falló la transferencia: {error}")
            self.transferida = False
            transferencia.marcar(self.id, "fallo")
            await self.decir_sistema("La transferencia falló. Discúlpate y toma el mensaje.")

    async def avisar_al_instante(self, m: dict):
        """El mensaje le llega ya, en texto y (si lo pidió) en voz: sirve aunque esté en ruta sin señal."""
        texto = aviso_voz.guion(self.ficha, m, datetime.now(LIMA))
        audio = await aviso_voz.sintetizar(texto, voz_piper(self.ficha)) if self.ficha.aviso_voz else ""
        # "celular" es SIEMPRE a quién se le manda el WhatsApp (el profesional), como en los demás avisos;
        # el número de quien llamó va aparte, para que n8n no le escriba por error a quien llamó.
        datos = {k: v for k, v in m.items() if k != "celular"}
        await self.avisos.enviar("secretaria_urgente" if m["urgente"] else "secretaria_mensaje", {
            **datos, "celular_de_quien_llamo": m.get("celular", ""), "cliente_id": self.ficha.cliente_id,
            "celular": self.ficha.movil, "texto": texto, "audio": audio})

    # ---------- emergencias ----------
    async def emergencia(self, motivo: str = ""):
        """Posible emergencia: ALERTA al instante por WhatsApp; nunca se pasa la llamada (Héctor 15-dic 16:56:
        si los cobradores descubren que "emergencia" pasa la llamada, todos lo dirían). El profesional decide."""
        if self.en_emergencia or self.jefe or not self.ficha:
            return
        self.en_emergencia = self.urgente = True
        self.mensajes.append({"nombre": self.nombre, "mensaje": f"POSIBLE EMERGENCIA: {motivo}", "urgente": True,
                              "celular": self.numero})
        from .emergencia import alertar
        await alertar(self.libreta, self.avisos, self.ficha, self.nombre, self.numero, motivo, datetime.now(LIMA))
        await self.decir_sistema(
            "POSIBLE EMERGENCIA: ya le hice sonar el celular al profesional y le mandé un WhatsApp con lo que dijo. "
            "NO pases la llamada. Di: 'Entiendo. Le aviso ahora mismo con su mensaje; si puede, le devuelve la llamada.' Si "
            "falta, pide nombre y apellido y un número para devolverle la llamada. Si hay riesgo de vida, indica "
            "llamar ya al 106 (SAMU), 116 (Bomberos) o 105 (Policía).")

    async def h_emergencia(self, p: FunctionCallParams):
        await p.result_callback({"estado": "alerta enviada al profesional; no se pasa la llamada"})
        self._tarea(self.emergencia(p.arguments.get("motivo", "")))

    # ---------- modo jefe ----------
    async def h_clave(self, p: FunctionCallParams):
        if self.fallos_clave >= MAX_FALLOS_CLAVE or bloqueos.bloqueado(self.ficha.cliente_id):
            await p.result_callback({"ok": False, "error": "demasiados intentos; despídete y llama a colgar"})
            return
        self.jefe_verificado = self.jefe and clave_correcta(p.arguments.get("clave", ""), self.ficha.clave_jefe)
        if self.jefe_verificado:
            bloqueos.acierto(self.ficha.cliente_id)
        else:
            self.fallos_clave += 1
            if bloqueos.fallo(self.ficha.cliente_id):   # recién se bloqueó: que el dueño lo sepa
                self._tarea(self.avisos.enviar("secretaria_clave_bloqueada", {
                    "cliente_id": self.ficha.cliente_id, "celular": self.ficha.movil, "texto": bloqueos.TEXTO}))
        await p.result_callback({"ok": self.jefe_verificado})

    async def h_ordenes(self, p: FunctionCallParams):
        if not (self.jefe and self.jefe_verificado):
            await p.result_callback({"error": "no autorizado"})
            return
        ordenes = [Orden.de_dict(o) for o in p.arguments.get("ordenes", []) if o.get("tipo") in TIPOS]
        hechas = await aplicar(self.libreta, self.ficha, ordenes, avisos=self.avisos)
        self.ordenes_jefe += hechas
        await p.result_callback({"confirmaciones": hechas})

    async def h_mi_dia(self, p: FunctionCallParams):
        if not (self.jefe and self.jefe_verificado):
            await p.result_callback({"error": "no autorizado"})
            return
        if not self.ficha.clave_jefe:
            # Solo tenemos el número que marcó, y ese se puede falsificar: sin clave no se lee nada de nadie.
            await p.result_callback({"error": "sin clave no puedo leerle sus llamadas ni su agenda por teléfono. Dile: "
                                              "'Por seguridad, primero cree su clave: escríbame por WhatsApp «mi clave» "
                                              "y la palabra que elija. Ahora mismo le puedo mandar el resumen por WhatsApp "
                                              "si me escribe «resumen».'"})
            return
        hoy = datetime.now(LIMA).date()
        await p.result_callback({"agenda": await agenda_de_hoy(self.libreta, self.ficha, hoy),
                                 "llamadas": await resumen_del_dia(self.libreta, self.ficha, hoy)})

    # ---------- configuración por voz ----------
    def _es_jefe(self) -> bool:
        return self.jefe and self.jefe_verificado

    def _avance(self, paso: str):
        """Anota que ese paso de la configuración ya se respondió (para retomar si se corta)."""
        if self.configurando and paso and paso not in self.ficha.avance_config:
            self.ficha.avance_config.append(paso)

    async def h_config_empezar(self, p: FunctionCallParams):
        if not self._es_jefe():
            await p.result_callback({"error": "no autorizado"})
            return
        if self.ficha.configurada:   # reconfigurar desde cero (lo de antes queda hasta que lo cambie)
            self.ficha.avance_config = []
        self.configurando = True
        await p.result_callback({"instrucciones": configuracion.instrucciones_configuracion(self.ficha)})

    async def h_trato(self, p: FunctionCallParams):
        if not self._es_jefe():
            await p.result_callback({"error": "no autorizado"})
            return
        a = p.arguments
        try:
            nuevo = configuracion.elegir_trato(self.ficha, profesion=a.get("profesion") or None,
                                               genero=a.get("genero") or None,
                                               tratamiento_elegido=a.get("tratamiento") or None,
                                               nombre=a.get("nombre") or None)
            if a.get("especialidad") is not None:
                self.ficha.especialidad = str(a.get("especialidad") or "")[:60]
        except ValueError as e:
            await p.result_callback({"error": str(e)})
            return
        self._avance("nombre" if a.get("nombre") else "")
        self._avance("profesion" if a.get("profesion") else "")
        self._avance("tratamiento" if a.get("tratamiento") else "")
        await self.libreta.guardar_ficha(self.ficha)
        await p.result_callback({"saludo_para_leer": nuevo})

    async def h_pago(self, p: FunctionCallParams):
        if not self._es_jefe():
            await p.result_callback({"error": "no autorizado"})
            return
        try:
            hecho = configuracion.anotar_pago(self.ficha, p.arguments.get("dia", 0), p.arguments.get("texto", ""),
                                              mes=int(p.arguments.get("mes") or 0))
        except (ValueError, TypeError) as e:
            await p.result_callback({"error": str(e)})
            return
        self._avance("pagos")
        await self.libreta.guardar_ficha(self.ficha)
        self.ordenes_jefe.append(hecho)
        await p.result_callback({"ok": hecho})

    async def h_cumple(self, p: FunctionCallParams):
        from . import cumpleanos
        if not self._es_jefe():
            await p.result_callback({"error": "no autorizado"})
            return
        a = p.arguments
        try:
            from datetime import date as _d
            _d(2024, int(a.get("mes", 0)), int(a.get("dia", 0)))
            hecho = cumpleanos.anotar(self.ficha, a.get("nombre", "").strip(), int(a["dia"]), int(a["mes"]))
        except (ValueError, TypeError, KeyError):
            await p.result_callback({"error": "fecha inválida"})
            return
        self._avance("cumpleanos")
        await self.libreta.guardar_ficha(self.ficha)
        self.ordenes_jefe.append(hecho)
        await p.result_callback({"ok": hecho})

    async def h_asistente(self, p: FunctionCallParams):
        from . import asistente
        if not self._es_jefe():
            await p.result_callback({"error": "no autorizado"})
            return
        dicho = asistente.elegir(self.ficha, "m" if p.arguments.get("voz") == "masculina" else "f")
        self._avance("asistente")
        await self.libreta.guardar_ficha(self.ficha)
        await p.result_callback({"decir": dicho, "nota": "la voz nueva se oye desde la próxima llamada"})

    async def h_nombre_asistente(self, p: FunctionCallParams):
        from . import asistente
        if not self._es_jefe():
            await p.result_callback({"error": "no autorizado"})
            return
        n = asistente.leer_nombre(p.arguments.get("nombre", ""))
        if not n:
            await p.result_callback({"error": "no entendí el nombre", "decir": asistente.pregunta_nombre(self.ficha)})
            return
        dicho = asistente.poner_nombre(self.ficha, n)
        self._avance("nombre_asistente")
        await self.libreta.guardar_ficha(self.ficha)
        await p.result_callback({"decir": dicho})

    async def h_funcion(self, p: FunctionCallParams):
        """Lo que contestó a una función del guion (o «cambia la regla de los bancos: córtalos»)."""
        if not self._es_jefe():
            await p.result_callback({"error": "no autorizado"})
            return
        clave, respuesta = p.arguments.get("clave", ""), p.arguments.get("respuesta", "")
        if clave not in configuracion.POR_CLAVE and clave not in ("recados_modo", "pagos_modo", "vehiculo", "hijos",
                                                                       "independiente"):
            await p.result_callback({"error": f"clave desconocida; hay: {', '.join(configuracion.POR_CLAVE)}"})
            return
        dicho = configuracion.responder(self.ficha, clave, respuesta)
        if not dicho:
            await p.result_callback({"no_entendi": "Repregunta en una frase corta, con las opciones."})
            return
        self._avance(clave)
        await self.libreta.guardar_ficha(self.ficha)
        self.ordenes_jefe.append(dicho)
        await p.result_callback({"decir": dicho})

    async def h_habilidad(self, p: FunctionCallParams):
        if not self._es_jefe():
            await p.result_callback({"error": "no autorizado"})
            return
        try:
            hecho = configuracion.activar(self.ficha, p.arguments.get("clave", ""), bool(p.arguments.get("activar")),
                                          p.arguments.get("hora", ""))
        except ValueError as e:
            await p.result_callback({"error": str(e)})
            return
        await self.libreta.guardar_ficha(self.ficha)
        self.ordenes_jefe.append(hecho)
        await p.result_callback({"ok": hecho})

    async def h_config_fin(self, p: FunctionCallParams):
        if not self._es_jefe():
            await p.result_callback({"error": "no autorizado"})
            return
        self.ficha.configurada = True
        self.ficha.avance_config = []
        await self.libreta.guardar_ficha(self.ficha)
        texto = configuracion.resumen(self.ficha)
        await self.avisos.enviar("secretaria_configurada", {"cliente_id": self.ficha.cliente_id,
                                                            "texto": legal.al_configurar(texto)})
        await p.result_callback({"decir": configuracion.cierre(self.ficha), "resumen_enviado_por_whatsapp": texto})
        # Terminó el cuestionario: la central cuelga sola aunque ella olvide llamar a colgar (Héctor 19-dic)
        self._tarea(self.terminar(demora=FIN_CONFIG_S))

    async def h_colgar(self, p: FunctionCallParams):
        await p.result_callback({"estado": "colgando"})
        self._tarea(self.terminar(demora=3.0))

    # ---------- cierre ----------
    def mensaje_de_respaldo(self):
        """Robot 20-dic: a veces la IA se despedía SIN llamar a tomar_mensaje ni agendar_cita y el recado se
        perdía. Si quien llamó habló y no quedó nada anotado, se guarda lo que dijo, tal cual."""
        if self.jefe or self.configurando or self.mensajes or self.citas or self.transferida or self.entregados:
            return
        texto = " ".join(t for t in self.dicho if t).strip()
        if len(texto.split()) < 4:      # solo «aló» o nada: no hay recado
            return
        self.mensajes.append({"nombre": self.nombre, "mensaje": texto[:800], "urgente": False,
                              "celular": self.numero, "empresa": "", "motivo": "",
                              "resumen": "(anotado de lo que dijo) " + texto[:300], "automatico": True})

    async def cerrar(self):
        for t in list(self._tareas):
            t.cancel()
        if not self.ficha:
            return
        self.mensaje_de_respaldo()
        logger.info(f"Secretaria anotó: nombre={self.nombre!r} citas={self.citas} mensajes="
                    f"{[(m.get('nombre'), m.get('celular'), m.get('mensaje'), m.get('automatico', False)) for m in self.mensajes]}")
        duracion = time.monotonic() - self.inicio
        # Héctor 15-dic 8:06: todo se cobra, MENOS la llamada para configurar la secretaria por voz.
        cobrable = 0 if self.configurando else duracion
        saldo, cruzo_80 = await minutos.registrar(self.libreta, self.ficha, cobrable)
        partes = ((["le di su aviso"] if self.ficha.aviso_del_dia and not self.jefe else [])
                  + [f"recado entregado ({x})" for x in self.entregados] + [f"cita {x}" for x in self.citas]
                  + [(f"de {m['empresa']}, " if m.get("empresa") else "") + f"mensaje: {m.get('resumen') or m['mensaje']}"
                     for m in self.mensajes] + (["te pasé la llamada"] if self.transferida else [])
                  + (["no pudiste contestar cuando te la pasé"] if self.vuelta else [])
                  + ([f"órdenes: {len(self.ordenes_jefe)}"] if self.jefe else []))
        await self.libreta.registrar_llamada(LlamadaDia(
            self.ficha.cliente_id, datetime.now(LIMA), self.numero, "jefe" if self.jefe else "secretaria",
            nombre=self.nombre, detalle="; ".join(partes) or "colgó sin dejar mensaje", urgente=self.urgente,
            segundos=minutos.a_cobrar(cobrable)))
        await self.avisos.enviar("secretaria_resumen", {
            "cliente_id": self.ficha.cliente_id, "llamada_id": self.id, "nombre": self.nombre, "numero": self.numero,
            "duracion_s": round(duracion), "recados_entregados": self.entregados, "citas": self.citas,
            "mensajes": self.mensajes, "transferida": self.transferida,
            "minutos_quedan": saldo.queda_s // 60,
        })
        if not self.jefe and not self.configurando:   # ¿dejó preguntas? → «¿qué le respondo cuando llame?»
            from . import respuestas
            for m in self.mensajes:
                if not m.get("urgente"):
                    await respuestas.anotar(self.libreta, self.avisos, self.ficha, self.nombre, self.numero,
                                            m.get("mensaje", ""), datetime.now(LIMA))
        if cruzo_80:
            texto = await minutos.mensaje_minutos_bajos(self.libreta, self.ficha, saldo,
                                                        aviso_voz.vocativo(self.ficha))
            await self.avisos.enviar("secretaria_minutos", {
                "cliente_id": self.ficha.cliente_id, "minutos_quedan": saldo.queda_s // 60, "texto": texto})


def _esquemas(s: SesionSecretaria) -> list[FunctionSchema]:
    return [
        FunctionSchema("ver_horarios_libres", "Próximas horas libres para una cita.", {}, [], handler=s.h_horarios),
        FunctionSchema("agendar_cita", "Reserva una cita en una hora libre (a nombre de quien llama).", {
            "inicio_iso": {"type": "string", "description": "El campo iso de ver_horarios_libres"},
            "celular": {"type": "string"}, "motivo": {"type": "string"},
        }, ["inicio_iso"], handler=s.h_agendar),
        FunctionSchema("tomar_mensaje", "Guarda un mensaje para el profesional (a nombre de quien llama).", {
            "mensaje": {"type": "string", "description": "Lo que dijo, con detalle"},
            "motivo": {"type": "string", "description": "La intención, de los motivos del perfil si calza"},
            "empresa": {"type": "string"},
            "resumen": {"type": "string", "description": "1-2 frases en tercera persona para el profesional"},
            "celular": {"type": "string"}, "urgente": {"type": "boolean"},
        }, ["mensaje"], handler=s.h_mensaje),
        FunctionSchema("identificar_persona", "Con el nombre y apellido de quien llama: recados y pase directo.", {
            "nombre_completo": {"type": "string", "description": "Nombre y apellido, ej. 'Juan García'"},
            "respuesta_control": {"type": "string"},
        }, ["nombre_completo"], handler=s.h_identificar),
        FunctionSchema("recado_entregado", "Marca un recado como ya entregado.",
                       {"id": {"type": "string"}}, ["id"], handler=s.h_entregado),
        FunctionSchema("transferir_al_profesional", "Pasa la llamada al celular del profesional: él oye quién es y "
                       "decide (1 = habla, 2 = mensaje). Si no contesta, la llamada vuelve contigo.", {
                           "motivo": {"type": "string", "description": "Para qué llama, en pocas palabras"}}, [],
                       handler=s.h_transferir),
        FunctionSchema("verificar_clave", "Solo con el jefe: revisa su clave.", {"clave": {"type": "string"}},
                       ["clave"], handler=s.h_clave),
        FunctionSchema("dar_ordenes", "Solo con el jefe: guarda sus órdenes.", {"ordenes": {
            "type": "array", "items": {"type": "object", "properties": {
                "tipo": {"type": "string", "enum": list(TIPOS)}, "nombre": {"type": "string"},
                "numero": {"type": "string"}, "texto": {"type": "string"},
                "fecha": {"type": "string", "description": "AAAA-MM-DD"},
                "hora": {"type": "string", "description": "HH:MM"}, "clave": {"type": "string"},
                "lugar": {"type": "string", "description": "Para ir: adónde"}},
                "required": ["tipo"]}}}, ["ordenes"], handler=s.h_ordenes),
        FunctionSchema("leer_mi_dia", "Solo con el jefe: su agenda y quién llamó hoy.", {}, [], handler=s.h_mi_dia),
        FunctionSchema("empezar_configuracion", "Solo con el jefe: guía para configurarte por voz.", {}, [],
                       handler=s.h_config_empezar),
        FunctionSchema("elegir_trato", "Solo con el jefe: cómo quiere que lo nombres. Devuelve el saludo para leérselo.", {
            "profesion": {"type": "string", "description": "medico, abogado, ingeniero, contador, arquitecto, "
                                                           "psicologo, odontologo, empresario o ninguna"},
            "genero": {"type": "string", "enum": ["m", "f"]},
            "tratamiento": {"type": "string", "description": "doctor, doctora, señor, señora, señorita, "
                                                             "titulo (su profesión) o nombre (solo su nombre)"},
            "nombre": {"type": "string", "description": "Su nombre completo"},
            "especialidad": {"type": "string", "description": "Opcional: cardiólogo, penalista, civil, ferretería… "
                                                              "('' si no tiene)"}}, [], handler=s.h_trato),
        FunctionSchema("elegir_asistente", "Solo con el jefe: ¿voz masculina o femenina para su asistente?", {
            "voz": {"type": "string", "enum": ["masculina", "femenina"]}}, ["voz"], handler=s.h_asistente),
        FunctionSchema("nombre_asistente", "Solo con el jefe: el nombre que le pone a su secretaria (Laura, Carlos…).", {
            "nombre": {"type": "string", "description": "Solo el nombre, 1 o 2 palabras"}}, ["nombre"],
            handler=s.h_nombre_asistente),
        FunctionSchema("configurar_funcion", "Solo con el jefe: guarda lo que contestó a una función del guion, o un "
                       "cambio que pide («cambia la regla de los bancos»). Devuelve la frase corta que debes decir.", {
            "clave": {"type": "string", "enum": list(configuracion.POR_CLAVE) + [
                "recados_modo", "pagos_modo", "vehiculo", "hijos", "independiente"]},
            "respuesta": {"type": "string", "description": "Lo que dijo, en sus palabras"}},
            ["clave", "respuesta"], handler=s.h_funcion),
        FunctionSchema("activar_habilidad", "Solo con el jefe: activa o apaga una habilidad tras su sí o no.", {
            "clave": {"type": "string", "enum": list(configuracion.POR_CLAVE)},
            "activar": {"type": "boolean"},
            "hora": {"type": "string", "description": "Solo agenda/resumen: otra hora que pidió, ej. '18:00'"}},
            ["clave", "activar"], handler=s.h_habilidad),
        FunctionSchema("anotar_pago", "Solo con el jefe: un pago de cada mes que le recordarás.", {
            "dia": {"type": "integer", "description": "Día del mes en que paga (1-31)"},
            "texto": {"type": "string", "description": "Qué paga, en infinitivo: 'pagar el internet'"},
            "mes": {"type": "integer", "description": "Solo si es anual (SOAT, DNI, aniversario): 1-12"}},
            ["dia", "texto"], handler=s.h_pago),
        FunctionSchema("anotar_cumpleanos", "Solo con el jefe: un cumpleaños que le recordarás.", {
            "nombre": {"type": "string", "description": "De quién, como lo dijo: 'su mamá', 'Juan Pérez'"},
            "dia": {"type": "integer"}, "mes": {"type": "integer", "description": "1-12"}},
            ["nombre", "dia", "mes"], handler=s.h_cumple),
        FunctionSchema("terminar_configuracion", "Solo con el jefe: guarda y devuelve lo que quedó, para leerlo.",
                       {}, [], handler=s.h_config_fin),
        FunctionSchema("emergencia", "Posible emergencia: avisa YA al profesional por WhatsApp (no pasa la llamada).",
                       {"motivo": {"type": "string"}}, [], handler=s.h_emergencia),
        FunctionSchema("colgar", "Termina la llamada después de despedirte.", {}, [], handler=s.h_colgar),
    ]


async def atender_una_llamada(cfg: Config, libreta, avisos: Avisos, ranura: int, hombre: bool = False):
    """hombre=True: ranura del «secretario» (voz masculina; Asterisk le manda los clientes que lo eligieron)."""
    from .asistente import VOZ_GEMINI_HOMBRE, VOZ_GEMINI_MUJER
    conexion = SIPConnection(user="secretario" if hombre else "secretaria", domain=cfg.sip_dominio, password=cfg.sip_password,
                             **cfg.ajustes_sip())
    transport = SIPTransport(conexion, SIPParams(audio_in_enabled=True, audio_out_enabled=True, auto_answer=False))
    sesion = SesionSecretaria(cfg, libreta, avisos)
    sesion.transport = transport
    llm = GeminiLiveLLMService(
        api_key=cfg.google_api_key,
        settings=GeminiLiveLLMService.Settings(
            model=cfg.modelo_gemini, voice=VOZ_GEMINI_HOMBRE if hombre else VOZ_GEMINI_MUJER, language=cfg.idioma,
            system_instruction=("Eres un secretario virtual." if hombre else "Eres una secretaria virtual.") + " Espera la ficha del cliente en mensajes [SISTEMA].",
            # Sin compresión, Gemini Live corta las sesiones de audio a los ~15 min; la configuración puede durar más.
            # Si Google cierra la conexión (~10 min), pipecat reconecta con el «handle» de reanudación.
            context_window_compression=ContextWindowCompressionParams(enabled=True),
        ),
        # True: el primer mensaje con run_llm («Saluda ahora») hace hablar a la IA. Con False el saludo
        # quedaba en el contexto sin respuesta y solo hablaba cuando quien llama decía algo (robot 19-dic).
        inference_on_context_initialization=True,
    )
    contexto = LLMContext(tools=_esquemas(sesion))
    agregadores = LLMContextAggregatorPair(contexto)
    # El detector va justo antes de la IA: ahí suben las transcripciones de lo que dice quien llama.
    pipeline = Pipeline([transport.input(), agregadores.user(), DetectorEmergencia(sesion), llm,
                         transport.output(), agregadores.assistant()])
    worker = PipelineWorker(pipeline, params=PipelineParams(audio_in_sample_rate=16000, audio_out_sample_rate=24000),
                            idle_timeout_secs=None)
    sesion.worker = worker
    atendida = asyncio.Event()

    @transport.connection.event_handler("incoming")
    async def al_entrar(connection, llamada):
        cab = llamada.get("sipHeaders", {}) or {}
        numero = normalizar(cab.get("X-Aduana-Origen") or llamada.get("sipFrom", ""))
        cliente = cab.get("X-Secretaria-Cliente", "")
        await sesion.preparar(cliente, numero, vuelta=cab.get("X-Secretaria-Vuelta", ""))
        if not sesion.ficha:
            logger.error(f"Secretaria: llamada sin ficha de cliente ({cliente!r}); se rechaza para que Asterisk siga")
            await connection.reject(480)
            await worker.queue_frame(EndFrame())
            return
        atendida.set()
        await llm.conectar()
        await connection.answer()

    @transport.event_handler("on_client_connected")
    async def al_conectar(_t, _p):
        await sesion.decir_sistema("Habla ahora." if sesion.vuelta else "Saluda ahora.")

    @transport.event_handler("on_client_disconnected")
    async def al_colgar(_t, _p):
        await worker.queue_frame(EndFrame())

    async def reciclar():  # la sesión de Gemini Live no debe quedar ociosa mucho rato
        await asyncio.sleep(REINICIO_SIN_LLAMADAS_S)
        if not atendida.is_set():
            await worker.queue_frame(EndFrame())

    # Ya no se recicla la ranura: Gemini se conecta recién al entrar la llamada, y al
    # reciclar se borraba el registro SIP compartido de las otras ranuras (llamadas sin contestar).
    reciclaje = asyncio.create_task(asyncio.sleep(0))
    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)
    logger.info(f"Secretaria ranura {ranura} lista")
    try:
        await runner.run()
    finally:
        reciclaje.cancel()
        if atendida.is_set():
            await sesion.cerrar()
