"""Una llamada atendida por Aduana: pipeline de voz, herramientas y cierre."""

from __future__ import annotations

import asyncio
import io
import os
import time
import uuid
import wave

import httpx

from loguru import logger
from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.frames.frames import EndFrame, LLMMessagesAppendFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair
from pipecat.processors.audio.audio_buffer_processor import AudioBufferProcessor
from pipecat.services.llm_service import FunctionCallParams
from pipecat.transports.sip.connection import SIPConnection
from pipecat.transports.sip.transport import SIPParams, SIPTransport
from pipecat.workers.runner import WorkerRunner

from comun import grabaciones

from .gemini_perezoso import GeminiPerezoso as GeminiLiveLLMService
from .almacen import RegistroLlamada, Reputacion, normalizar
from .avisos import Avisos, decisiones
from .bromas import mirar_contacto
from .config import Config
from .clientes import clientes
from .correlacion import Resultado as Suscriptor
from .horario import horario_prohibido
from .emergencias import es_emergencia
from .personajes import PERSONAJES, PERSONAJE_POR_DEFECTO
from .planes import planes
from .prompts import INSTRUCCION_POR_ACCION, instrucciones_sistema, mensaje_sistema
from .puntaje import (
    Accion,
    Categoria,
    ConfigUsuario,
    Resultado,
    SenalesConversacion,
    SenalesPrevias,
    evaluar,
    puntaje_previo,
)
from .senales_audio import DetectorSilencioInicial

# Puntaje previo desde el cual se rechaza sin contestar (spam ya confirmado por la red).
RECHAZO_DIRECTO = 85
SEGUNDOS_COLGO_RAPIDO = 6
def _tema_de(texto: str, categoria: str) -> str:
    """Para elegir la frase de ofrecimiento de los abuelitos."""
    t = (texto or "").lower()
    for clave, palabras in {
        "prestamo": ("préstamo", "prestamo", "crédito", "credito"),
        "tarjeta": ("tarjeta",), "premio": ("premio", "ganador", "sorteo"),
        "encuesta": ("encuesta",), "seguro": ("seguro",),
    }.items():
        if any(p in t for p in palabras):
            return clave
    return "cobranza" if categoria == "cobranza" else ""


# Segundos entre el aviso de despedida y el corte.
AVISO_ANTES_DEL_CORTE_S = 8


def _esquemas(sesion: "SesionLlamada") -> list[FunctionSchema]:
    return [
        FunctionSchema(
            name="evaluar_llamada",
            description="Reporta lo que sabes de la persona que llama. El servidor responde con la acción a seguir.",
            properties={
                "categoria": {"type": "string", "enum": [c.value for c in Categoria]},
                "confianza": {"type": "number", "description": "0 a 1: qué tan segura estás de la categoría"},
                "nombre": {"type": "string"},
                "empresa": {"type": "string"},
                "motivo": {"type": "string", "description": "Motivo en palabras de la persona"},
                "nombre_formal": {"type": "boolean", "description": "Preguntó por el titular con nombre completo o como 'el titular'"},
                "pide_dni": {"type": "boolean", "description": "Pidió DNI, datos personales o validar datos"},
                "eufemismo": {"type": "boolean", "description": "Usó frases como 'actualizar datos', 'regularizar', 'beneficio pre-aprobado'"},
                "prueba_conocimiento": {"type": "string", "enum": ["aprobada", "fallida", "no_aplica"]},
            },
            required=["categoria", "confianza", "motivo"],
            handler=sesion.h_evaluar,
        ),
        FunctionSchema(
            name="consultar_titular",
            description="Sala de Espera: avisa al titular por WhatsApp para que decida si atiende.",
            properties={"resumen": {"type": "string", "description": "Quién llama y para qué, en una línea"}},
            required=["resumen"],
            handler=sesion.h_consultar,
        ),
        FunctionSchema(
            name="transferir_al_titular",
            description="Pasa la llamada al celular del titular.",
            properties={},
            required=[],
            handler=sesion.h_transferir,
        ),
        FunctionSchema(
            name="tomar_mensaje",
            description="Guarda el mensaje para el titular.",
            properties={
                "mensaje": {"type": "string"},
                "telefono_retorno": {"type": "string"},
            },
            required=["mensaje"],
            handler=sesion.h_mensaje,
        ),
        FunctionSchema(
            name="colgar",
            description="Termina la llamada después de despedirte.",
            properties={"motivo": {"type": "string"}},
            required=[],
            handler=sesion.h_colgar,
        ),
    ]


class SesionLlamada:
    def __init__(self, cfg: Config, almacen, avisos: Avisos, numero: str, reputacion: Reputacion):
        self.cfg = cfg
        self.almacen = almacen
        self.avisos = avisos
        self.id = uuid.uuid4().hex[:12]
        self.numero = numero
        self.atendida = False
        self.rechazada = False
        self.de_cliente(cfg)
        self.preparar(numero, reputacion)
        self.conv = SenalesConversacion()
        self.resultado = None
        self.datos: dict = {}
        self.mensaje = ""
        self.inicio_bot_habla: float | None = None
        self.transferida = False
        self.broma = False              # contacto con broma aceptada por el suscriptor
        self.contacto_sin_broma = False # contacto sin aceptación: jamás se trolea
        self.suscriptor: Suscriptor | None = None
        self.worker: PipelineWorker | None = None
        self.transport: SIPTransport | None = None
        self._tareas: set[asyncio.Task] = set()

    def de_cliente(self, cfg: Config):
        """La ranura espera sin dueño; al entrar la llamada toma los ajustes de SU cliente."""
        self.cfg = cfg
        self.cfg_usuario = ConfigUsuario(
            trolear_cobranza=cfg.trolear_cobranza,
            trolear_spam=cfg.trolear_spam,
            palabras_permitidas=cfg.palabras_permitidas,
            palabras_bloqueadas=cfg.palabras_bloqueadas,
        )

    async def avisar(self, evento: str, datos: dict):
        """WhatsApp al cliente de esta llamada: `para` es su celular y n8n no manda a ningún otro."""
        await self.avisos.enviar(evento, {"llamada_id": self.id, "numero": self.numero,
                                          "para": self.cfg.telefono_titular, "usuario_id": self.cfg.titular_id,
                                          **datos})

    def preparar(self, numero: str, reputacion: Reputacion):
        """Carga el número y su reputación cuando entra la llamada."""
        cfg = self.cfg
        self.numero = numero
        self.reputacion = reputacion
        self.inicio = time.monotonic()
        self.prohibido = horario_prohibido()
        self.previas = SenalesPrevias(
            en_lista_blanca=numero in cfg.lista_blanca,
            en_lista_negra=numero in cfg.lista_negra,
            reportes_spam=reputacion.reportes_spam,
            usuarios_distintos_ultima_hora=reputacion.usuarios_distintos_ultima_hora,
            vecinos_spam=reputacion.vecinos_spam,
            llamadas_hoy_al_usuario=reputacion.llamadas_hoy_al_usuario,
            horario_prohibido=self.prohibido,
            visto_antes=reputacion.visto_antes,
        )

    # ---------- utilidades ----------
    def _tarea(self, coro):
        t = asyncio.create_task(coro)
        self._tareas.add(t)
        t.add_done_callback(self._tareas.discard)

    async def decir_sistema(self, texto: str):
        if self.worker:
            await self.worker.queue_frame(LLMMessagesAppendFrame([mensaje_sistema(texto)], run_llm=True))

    async def terminar(self, demora: float = 0.0):
        if demora:
            await asyncio.sleep(demora)
        if self.worker:
            await self.worker.queue_frame(EndFrame())

    async def mirar_contacto(self, usuario_id: str):
        """¿Es un contacto del suscriptor? ¿Aceptó la responsabilidad de hacerle una broma?"""
        if es_emergencia(self.numero, self.cfg.emergencias):
            return
        self.broma, self.contacto_sin_broma = await mirar_contacto(self.almacen, usuario_id, self.numero)
        if self.broma or self.contacto_sin_broma:
            # A un contacto tampoco se le rechaza la llamada por la lista negra o los reportes.
            self.previas.en_lista_negra = False
            self.previas.reportes_spam = 0

    def _reglas_contactos(self, r: Resultado) -> Resultado:
        if self.broma:
            return Resultado(r.puntaje, Accion.PIRATA, ["broma a contacto, aceptada por el suscriptor"])
        if self.contacto_sin_broma and r.accion in (Accion.PIRATA, Accion.ESCUDO, Accion.COLGAR):
            return Resultado(r.puntaje, Accion.BUZON, r.motivos + ["es un contacto sin broma aceptada: no se trolea"],
                             r.infraccion_horario)
        return r

    # ---------- herramientas ----------
    async def h_evaluar(self, params: FunctionCallParams):
        a = params.arguments
        try:
            cat = Categoria(a.get("categoria", "desconocido"))
        except ValueError:
            cat = Categoria.DESCONOCIDO
        self.datos.update({k: a.get(k, "") for k in ("nombre", "empresa", "motivo")})
        self.conv.categoria = cat
        self.conv.confianza = float(a.get("confianza", 0) or 0)
        self.conv.nombre_formal = bool(a.get("nombre_formal"))
        self.conv.pide_dni = bool(a.get("pide_dni"))
        self.conv.eufemismo = bool(a.get("eufemismo"))
        self.conv.prueba_conocimiento = a.get("prueba_conocimiento", "no_aplica")
        self.conv.texto = " ".join(str(a.get(k, "")) for k in ("nombre", "empresa", "motivo"))

        self.resultado = self._reglas_contactos(evaluar(self.previas, self.conv, self.cfg_usuario))
        r = self.resultado
        logger.info(f"[{self.id}] {self.numero} → {r.puntaje} pts, {r.accion} ({'; '.join(r.motivos)})")

        if r.accion == Accion.PIRATA:
            troleo = await planes.tomar(self.cfg.titular_id)
            if troleo == "colgar":
                logger.info(f"[{self.id}] Sin troleadas en su plan: se despide y cuelga")
                await params.result_callback({"accion": "colgar", "instruccion": "Di que no está interesado, despídete en una frase y llama a colgar."})
                return
            if troleo == "grabado":
                # Se acabaron las troleadas en vivo del plan: siguen los abuelitos grabados, sin IA.
                logger.info(f"[{self.id}] Pasa a los abuelitos grabados")
                await params.result_callback({"estado": "pasando a los abuelitos"})
                self._tarea(self._pasar_a_grabados())
                return
            self._tarea(self._limite_troleo())
        await params.result_callback({"accion": r.accion.value, "instruccion": INSTRUCCION_POR_ACCION[r.accion]})

    async def _pasar_a_grabados(self):
        tema = _tema_de(self.conv.texto, self.conv.categoria.value)
        error = await self.transport.sip_refer({
            "toEndPoint": f"sip:abuelitos-{tema or 'general'}@127.0.0.1",
            "sipHeaders": {"X-Aduana-Llamada": self.id},
        })
        if error:
            logger.error(f"[{self.id}] No se pudo pasar a los grabados: {error}")
            await self.terminar()

    async def h_consultar(self, params: FunctionCallParams):
        resumen = params.arguments.get("resumen", "")
        espera = decisiones.abrir(self.id, self.cfg.telefono_titular)
        await self.avisar("sala_espera", {
            "resumen": resumen,
            "puntaje": self.resultado.puntaje if self.resultado else None,
            "segundos": self.cfg.segundos_sala_espera,
        })
        self._tarea(self._esperar_decision(espera))
        await params.result_callback({"estado": "consulta enviada; mantén la conversación mientras llega la respuesta"})

    async def _esperar_decision(self, espera: asyncio.Future):
        try:
            decision = await asyncio.wait_for(espera, timeout=self.cfg.segundos_sala_espera)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            decision = "sin_respuesta"
            decisiones.cerrar(self.id)
        if decision == "si":
            await self.decir_sistema("El titular dijo SÍ. Di 'Un momento, le comunico' y llama a transferir_al_titular.")
        elif decision == "no":
            await self.decir_sistema("El titular dijo NO. Di que no está disponible, ofrece tomar un mensaje y luego llama a colgar.")
        else:
            await self.decir_sistema("El titular no respondió. Di 'No logré ubicarlo, ¿le dejo su mensaje?', usa tomar_mensaje y luego colgar.")

    async def h_transferir(self, params: FunctionCallParams):
        await params.result_callback({"estado": "transfiriendo"})
        self.transferida = True
        await asyncio.sleep(1.5)  # deja terminar "le comunico"
        error = await self.transport.sip_refer({
            "toEndPoint": self.cfg.destino_transferencia,
            "sipHeaders": {"X-Aduana-Origen": self.numero, "X-Aduana-Llamada": self.id},
        })
        if error:
            logger.error(f"[{self.id}] Falló la transferencia: {error}")
            self.transferida = False
            await self.decir_sistema("La transferencia falló. Discúlpate, toma un mensaje con tomar_mensaje y luego colgar.")

    async def h_mensaje(self, params: FunctionCallParams):
        a = params.arguments
        self.mensaje = a.get("mensaje", "")
        await self.avisar("mensaje", {
            "mensaje": self.mensaje, "telefono_retorno": a.get("telefono_retorno", ""), **self.datos,
        })
        await params.result_callback({"estado": "mensaje guardado"})

    async def h_colgar(self, params: FunctionCallParams):
        await params.result_callback({"estado": "colgando"})
        self._tarea(self.terminar(demora=3.0))

    async def _limite_troleo(self):
        maximo = self.cfg.minutos_max_troleo * 60
        await asyncio.sleep(maximo)
        await self.decir_sistema("Se acabó el tiempo del troleo. Despídete con la frase típica del personaje y llama a colgar.")
        await asyncio.sleep(AVISO_ANTES_DEL_CORTE_S)
        await self.terminar()

    async def corte_duro(self):
        """Ninguna llamada pasa de segundos_corte_duro, diga lo que diga la IA.

        Si la llamada se transfirió al titular, el corte ya no aplica: la conversación
        sigue entre el titular y quien llama, sin bot.
        """
        total = max(15, self.cfg.segundos_corte_duro)
        await asyncio.sleep(total - AVISO_ANTES_DEL_CORTE_S)
        if self.transferida:
            return
        await self.decir_sistema("Se acabó el tiempo de la llamada. Despídete en una frase y llama a colgar.")
        await asyncio.sleep(AVISO_ANTES_DEL_CORTE_S)
        if not self.transferida:
            logger.info(f"[{self.id}] Corte duro a los {total} s")
            await self.terminar()

    # ---------- señales de audio ----------
    async def al_detectar_silencio(self, silencio_ms: int | None, hablo_primero: bool):
        self.conv.silencio_inicial_ms = silencio_ms if hablo_primero else None
        self.inicio_bot_habla = time.monotonic()
        if not hablo_primero:
            # Nadie habló: saluda el bot. (Si la persona habló, Gemini ya responde solo.)
            await self.decir_sistema("La persona no ha hablado. Saluda ahora.")

    # ---------- cierre ----------
    def transcripcion(self, contexto: LLMContext) -> str:
        lineas = []
        for m in contexto.get_messages():
            rol, cont = m.get("role"), m.get("content")
            if rol not in ("user", "assistant") or not isinstance(cont, str):
                continue
            quien = "Sistema" if cont.startswith("[SISTEMA]") else ("Llama" if rol == "user" else "Aduana")
            lineas.append(f"{quien}: {cont}")
        return "\n".join(lineas)

    def _accion_final(self) -> str:
        if self.transferida:
            return "transferida"
        if not self.resultado:
            return "sin_evaluar"
        if self.broma and self.resultado.accion == Accion.PIRATA:
            # No es "pirata": así no cuenta como reporte de spam de ese número en la red
            # ni va a revisión para Radio Chacota (es la voz de un familiar o amigo).
            return "broma"
        return self.resultado.accion.value

    async def cerrar(self, contexto: LLMContext, ruta_audio: str | None):
        decisiones.cerrar(self.id)
        for t in list(self._tareas):
            t.cancel()
        duracion = time.monotonic() - self.inicio
        hablo = self.inicio_bot_habla
        colgo_rapido = (
            self.resultado is None and hablo is not None
            and not (self.broma or self.contacto_sin_broma)  # colgar rápido no vuelve spam a un contacto
            and time.monotonic() - hablo < SEGUNDOS_COLGO_RAPIDO
        )
        r = self.resultado
        grabacion = ""
        if ruta_audio:
            grabacion = await self.almacen.subir_grabacion(ruta_audio, os.path.basename(ruta_audio))
        reg = RegistroLlamada(
            usuario_id=self.cfg.titular_id,
            numero=self.numero,
            categoria=self.conv.categoria.value,
            puntaje=r.puntaje if r else 0,
            accion=self._accion_final(),
            motivos=r.motivos if r else [],
            nombre_declarado=self.datos.get("nombre", ""),
            empresa=self.datos.get("empresa", ""),
            motivo_declarado=self.datos.get("motivo", ""),
            silencio_inicial_ms=self.conv.silencio_inicial_ms,
            duracion_s=round(duracion, 1),
            colgo_rapido=colgo_rapido,
            infraccion_horario=bool(r and r.infraccion_horario),
            transcripcion=self.transcripcion(contexto),
            grabacion=grabacion,
            mensaje=self.mensaje,
        )
        await self.almacen.guardar_llamada(reg)
        await self.avisar("resumen", {
            "accion": reg.accion,
            "puntaje": reg.puntaje, "categoria": reg.categoria, "duracion_s": reg.duracion_s,
            "infraccion_horario": reg.infraccion_horario, "grabacion": grabacion, **self.datos,
            "suscriptor_metodo": self.suscriptor.metodo if self.suscriptor else "sin_dato",
        })
        if ruta_audio and reg.accion == "pirata":
            await self.a_revision(os.path.basename(ruta_audio), reg)
        logger.info(f"[{self.id}] Llamada cerrada: {reg.accion}, {reg.duracion_s} s")

    async def a_revision(self, archivo: str, reg: RegistroLlamada):
        """Las llamadas troleadas van a revisión humana (candidatas a Radio Chacota)."""
        if not self.cfg.postllamada_url:
            return
        try:
            async with httpx.AsyncClient(timeout=5.0) as c:
                await c.post(f"{self.cfg.postllamada_url}/procesar", json={
                    "archivo": archivo, "categoria": reg.categoria, "duracion_s": reg.duracion_s})
        except Exception as e:
            logger.error(f"[{self.id}] No se pudo mandar a revisión: {e}")


def _guardar_wav(ruta: str, audio: bytes, rate: int, canales: int) -> bool:
    """Guarda el audio ya cifrado. False si no hay clave: no queda grabación."""
    en_memoria = io.BytesIO()
    with wave.open(en_memoria, "wb") as w:
        w.setnchannels(canales)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(audio)
    return grabaciones.guardar(ruta, en_memoria.getvalue())


REINICIO_SIN_LLAMADAS_S = 9 * 60  # la sesión de Gemini Live no debe quedar abierta y ociosa mucho rato


async def atender_una_llamada(cfg: Config, almacen, avisos: Avisos, ranura: int):
    """Prepara una ranura, espera UNA llamada, la atiende y termina.

    main.py vuelve a llamar a esta función en bucle para cada ranura.
    """
    conexion = SIPConnection(
        user=cfg.sip_usuario,
        domain=cfg.sip_dominio,
        password=cfg.sip_password,
        **cfg.ajustes_sip(),
    )
    transport = SIPTransport(conexion, SIPParams(audio_in_enabled=True, audio_out_enabled=True, auto_answer=False))
    personaje = PERSONAJES.get(cfg.personaje, PERSONAJES[PERSONAJE_POR_DEFECTO])
    sesion = SesionLlamada(cfg, almacen, avisos, numero="", reputacion=Reputacion())
    sesion.transport = transport

    llm = GeminiLiveLLMService(
        api_key=cfg.google_api_key,
        settings=GeminiLiveLLMService.Settings(
            model=cfg.modelo_gemini,
            voice=personaje.voz,
            language=cfg.idioma,
            system_instruction=instrucciones_sistema(cfg.titular_nombre, personaje.clave, cfg.nivel_picardia),
        ),
        # True: el primer mensaje con run_llm («Saluda ahora») hace hablar a la IA. Con False el saludo
        # quedaba en el contexto sin respuesta y solo hablaba cuando quien llama decía algo (robot 19-dic).
        inference_on_context_initialization=True,
    )
    contexto = LLMContext(tools=_esquemas(sesion))
    agregadores = LLMContextAggregatorPair(contexto)
    grabadora = AudioBufferProcessor()
    detector = DetectorSilencioInicial(sesion.al_detectar_silencio)
    ruta_audio: dict = {}
    hubo_llamada = asyncio.Event()

    pipeline = Pipeline([
        transport.input(),
        detector,
        agregadores.user(),
        llm,
        transport.output(),
        grabadora,
        agregadores.assistant(),
    ])
    worker = PipelineWorker(pipeline, params=PipelineParams(audio_in_sample_rate=16000, audio_out_sample_rate=24000),
                            idle_timeout_secs=None)
    sesion.worker = worker

    @transport.connection.event_handler("incoming")
    async def al_entrar(connection, llamada):
        hubo_llamada.set()
        cabeceras = llamada.get("sipHeaders", {}) or {}
        numero = normalizar(cabeceras.get("X-Aduana-Origen") or llamada.get("sipFrom", ""))
        suscriptor = await clientes.identificar(
            cabeceras.get("X-Aduana-Llamada", ""), numero,
            cabeceras.get("X-Aduana-Diversion", ""), cabeceras.get("X-Aduana-History", ""),
        )
        sesion.suscriptor = suscriptor
        logger.info(f"Llamada de {numero or 'oculto'} para {suscriptor.usuario_id or '¿?'} ({suscriptor.metodo})")
        if not suscriptor.usuario_id:
            await connection.reject(603)
            await worker.queue_frame(EndFrame())
            return
        cfg = await clientes.config_de(suscriptor.usuario_id)
        sesion.de_cliente(cfg)
        personaje = PERSONAJES.get(cfg.personaje, PERSONAJES[PERSONAJE_POR_DEFECTO])
        llm.poner_libreto(personaje.voz, instrucciones_sistema(cfg.titular_nombre, personaje.clave,
                                                               cfg.nivel_picardia))
        reput = await almacen.reputacion(numero, cfg.titular_id)
        await almacen.registrar_llegada(numero, cfg.titular_id)
        sesion.preparar(numero, reput)
        if es_emergencia(numero, cfg.emergencias):
            # Emergencias: nunca se trolean ni se rechazan; pasan directo al titular.
            sesion.previas.en_lista_blanca = True
        await sesion.mirar_contacto(cfg.titular_id)
        pts, motivos = puntaje_previo(sesion.previas)
        # Spam ya confirmado y el usuario no quiere trolear: se rechaza sin gastar IA.
        es_contacto = sesion.broma or sesion.contacto_sin_broma
        if (sesion.previas.en_lista_negra or pts >= RECHAZO_DIRECTO) and not cfg.trolear_spam and not es_contacto:
            logger.info(f"Rechazo directo {numero}: {pts} pts ({'; '.join(motivos)})")
            sesion.rechazada = True
            await connection.reject(603)
            await worker.queue_frame(EndFrame())
            return
        await llm.conectar()
        await connection.answer()

    @transport.event_handler("on_client_connected")
    async def al_conectar(_t, _p):
        sesion.atendida = True
        sesion._tarea(sesion.corte_duro())
        await grabadora.start_recording()
        detector.iniciar()

    @transport.event_handler("on_client_disconnected")
    async def al_colgar(_t, _p):
        await worker.queue_frame(EndFrame())

    @grabadora.event_handler("on_audio_data")
    async def al_audio(_proc, audio, rate, canales):
        if audio:
            ruta = os.path.join(cfg.carpeta_grabaciones, f"{sesion.id}{grabaciones.EXT}")
            if _guardar_wav(ruta, audio, rate, canales):
                ruta_audio["ruta"] = ruta

    async def reciclar():
        await asyncio.sleep(REINICIO_SIN_LLAMADAS_S)
        if not hubo_llamada.is_set():
            logger.debug(f"Ranura {ranura}: sin llamadas, se recicla la sesión")
            await worker.queue_frame(EndFrame())

    # Ya no se recicla la ranura: Gemini se conecta recién al entrar la llamada, y al
    # reciclar se borraba el registro SIP compartido de las otras ranuras (llamadas sin contestar).
    reciclaje = asyncio.create_task(asyncio.sleep(0))
    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)
    logger.info(f"Ranura {ranura} lista, esperando llamada…")
    try:
        await runner.run()
    finally:
        reciclaje.cancel()
        if sesion.atendida:
            await grabadora.stop_recording()
            await sesion.cerrar(contexto, ruta_audio.get("ruta"))
