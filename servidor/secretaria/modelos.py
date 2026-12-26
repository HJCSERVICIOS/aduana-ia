"""Datos de la Secretaria VIP: ficha del cliente, planes, recados y citas."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

# Planes de la Secretaria VIP (Héctor 15-dic 8:24). Sin plan básico: se entra con una PRUEBA
# gratis de 15 min durante 7 días; luego VIP. Minutos = 75 % de lo anterior (regla de 3: 60→45). Al pasar el tope, la llamada no se pierde: va al buzón.
# "ilimitado" tiene un tope de uso justo (minutos) para que un solo cliente no nos haga perder.
PLANES = {
    "prueba": {"precio": 0.00, "minutos": 15, "dias": 7, "prueba": True},
    "vip_59": {"precio": 59.90, "minutos": 45},
    "vip_75": {"precio": 75.90, "minutos": 57},
    # Héctor 19-dic y 25-dic: S/79,90. 60 minutos (decidido el 25-dic).
    "vip_79": {"precio": 79.90, "minutos": 60, "principal": True},
    "vip_99": {"precio": 99.90, "minutos": 75},
    # Registrado pero apagado: falta que pague, que active su código o se desafilió (activacion.py, 25-dic).
    "por_pagar": {"precio": 0.00, "minutos": 0, "dias": 0, "prueba": True, "por_pagar": True},
    "ilimitado": {"precio": 400.00, "minutos": 750, "ilimitado": True},  # uso justo: 750 min/mes (Héctor 8:31)
}
PLAN_POR_DEFECTO = "prueba"
# «Activación asistida» (Héctor 25-dic; en el código y la base sigue como inscripcion): se suma al primer mes de cualquier plan, en un solo Yape, y se paga una sola vez.
# No se devuelve al desafiliarse: es la compra de la aplicación (Héctor 25-dic).
INSCRIPCION = 50.00
# Recargas del mes (PROVISIONAL, falta que Héctor las fije): ~S/1,15 por minuto, algo más caras que
# subir de plan (~S/1), para que convenga subir.
RECARGAS = {"30": {"precio": 34.90, "minutos": 30}, "60": {"precio": 68.90, "minutos": 60}}
# Lo que descuenta cada aviso que la secretaria manda por su cuenta (Héctor 15-dic: también gastan).
SEGUNDOS_RECORDATORIO = 10        # recordatorio o aviso por WhatsApp en texto
SEGUNDOS_RECORDATORIO_VOZ = 20    # con nota de voz
AVISO_CONSUMO = 0.8  # se avisa al cliente cuando gastó el 80 % de sus minutos

DIAS = ("lun", "mar", "mie", "jue", "vie", "sab", "dom")


@dataclass
class Tramo:
    """Un bloque de atención: 09:00-13:00."""
    desde: time
    hasta: time

    @classmethod
    def de_texto(cls, texto: str) -> "Tramo":
        a, b = texto.split("-")
        return cls(time.fromisoformat(a.strip()), time.fromisoformat(b.strip()))


@dataclass
class Ficha:
    """Todo lo que la secretaria sabe del profesional al que atiende."""
    cliente_id: str             # el mismo id de usuario que usa Aduana (correlación)
    negocio: str                # "Estudio Jurídico Pérez"
    profesional: str            # cómo lo nombra la secretaria: "la señorita María Suárez", "el doctor Pedro
                                # Pérez" o solo "María Suárez". Se arma con tratamiento + nombre (tratamiento.py)
    # Saludo exacto. Vacío = "Buenos días, soy la secretaria del doctor Pedro Pérez." (con la profesión)
    saludo: str = ""
    rubro: str = "otro"         # profesión: ver profesiones.py (medico, psicologo, abogado, ingeniero...); "otro" = ninguna
    ultimo_mensaje: str = ""    # ISO: la última vez que el cliente nos escribió (ventana de 24 h de WhatsApp = gratis)
    timbrazo: str = ""          # AAAA-MM-DD: ese día le dimos el timbrazo y esperamos que escriba
    ordenes_no: str = ""        # AAAA-MM-DD: ese día dijo «no» a «¿necesita dar órdenes?» → no se le insiste
    profesion: str = ""         # como la dijo el cliente, cualquiera ("enfermera", "nutricionista"); "" = no tiene
    nombre: str = ""            # "María Suárez"
    tratamiento: str = ""       # señor | señora | señorita | doctora | ingeniero... | "nombre" (solo el nombre)
    genero: str = "m"           # "m" | "f": doctor/doctora, ingeniero/ingeniera
    asistente: str = "f"        # "f" | "m": su asistente es mujer u hombre (voz y textos; Héctor 23:41)
    nombre_asistente: str = ""  # «Laura»: cómo se llama su secretaria; la app la despierta con «Secretaria Laura»
    especialidad: str = ""     # "cardiólogo", "penalista", "ferretería" (Héctor 16-dic 02:53)
    movil: str = ""             # celular del profesional (para transferir)
    plan: str = PLAN_POR_DEFECTO
    productos: list[str] = field(default_factory=lambda: ["secretaria"])  # + "aduana"
    # Horario de citas por día: {"lun": ["09:00-13:00", "15:00-19:00"], ...}
    horario: dict[str, list[str]] = field(default_factory=dict)
    minutos_por_cita: int = 30
    direccion: str = ""
    datos_utiles: str = ""      # tarifas, requisitos, lo que puede contestar
    # Preguntas frecuentes: [{"p": "¿Atienden sábados?", "r": "Sí, de 9 a 1"}]
    preguntas: list[dict] = field(default_factory=list)
    # Web o perfil de Google Maps: de ahí se arma la ficha sola al dar de alta (como Rosie)
    web: str = ""
    # Lo que la secretaria aprendió de esa web (web_negocio.py): {"fecha", "texto", "preguntas", "huella"}.
    aprendido_web: dict = field(default_factory=dict)
    web_pendiente: dict = field(default_factory=dict)   # lo leído, esperando su «sí» para guardarlo
    # Google Calendar conectado (google_calendar.py). El token va CIFRADO; nunca sale por la API.
    google_token: str = ""
    google_calendario: str = "primary"
    google_desde: str = ""
    calendario_version: int = 0   # sube con «cerrar sesiones»: el enlace .ics anterior deja de servir
    # Quién puede pasar al celular del profesional: "nadie" | "contactos" | "urgentes"
    transferir: str = "urgentes"
    aviso_del_dia: str = ""     # "Estoy viajando a Chiclayo en avión; aterrizo a las 9 de la noche"
    aviso_desde: str = ""       # ISO: cuándo lo dio (para el resumen de quién llamó mientras tanto)
    aviso_hasta: str = ""       # ISO: cuándo vence solo; vacío = hasta el fin del día
    # Pase directo: estas personas van al celular sin pasar por la secretaria ni gastar IA.
    # [{"nombre": "Luisa (esposa)", "numero": "987654321"}]. Sin número: se reconoce por nombre.
    pase_directo: list[dict] = field(default_factory=list)
    # Mensajes con preguntas que esperan la respuesta del jefe (respuestas.py):
    # [{"nombre": "María del Carmen García", "numero": "9...", "mensaje": "...", "fecha": ISO,
    #   "respuesta": "" | lo que dijo el jefe (ya es recado; falta decidir si se le avisa ya)}]
    por_responder: list[dict] = field(default_factory=list)
    # Héctor 15-dic 22:20: ¿la secretaria agenda sola ("sola") o consulta cada cita/reunión ("consultar")?
    agendar: str = "consultar"
    # Citas o reuniones que pidieron y esperan el OK del jefe: [{"cita_id", "nombre", "numero", "inicio", "motivo",
    #   "fecha"}]
    por_confirmar: list[dict] = field(default_factory=list)
    # Pagos de cada mes que la secretaria le recuerda la mañana de ese día: [{"dia": 11, "texto": "pagar la
    # pensión de sus hijos"}] (pagos_mes.py). Y lo que se les dice a empresas que llaman: {"BBVA": "córtales"|texto}
    pagos_mes: list[dict] = field(default_factory=list)
    respuestas_empresa: dict[str, str] = field(default_factory=dict)
    ofrecer_pago: dict = field(default_factory=dict)
    pagos_sin_fecha: list[str] = field(default_factory=list)
    cumpleanos: list[dict] = field(default_factory=list)   # [{"nombre": "su mamá", "dia": 3, "mes": 5}]
    pidio_cumple: str = ""      # AAAA-MM-DD: ese día ya le pidió un cumpleaños (de a pocos, uno al día)   # claves de pagos_mes.COMUNES: se le pide la fecha   # {"dia": 13, "texto": ...} esperando su «sí»
    ultimo_insistir: str = ""   # ISO: la última vez que le preguntó por sus pendientes (cada 2 h en la ventana)
    # Agenda de contactos del profesional (de la app o de vCards por WhatsApp): {"Carmen Suárez": "987..."}
    contactos: dict[str, str] = field(default_factory=dict)
    # Clave del jefe: el profesional la dice al llamar para dar órdenes (el número se puede falsificar)
    clave_jefe: str = ""
    # "resumen": los mensajes llegan en el resumen diario (y los urgentes al instante).
    # "inmediato": cada mensaje llega apenas cuelga quien llamó (para quien está en ruta o sin señal).
    modo_aviso: str = "resumen"
    # Pasos de la configuración por voz ya respondidos (si se corta la llamada, se retoma desde ahí)
    avance_config: list[str] = field(default_factory=list)
    aviso_voz: bool = False     # además del texto, una nota de voz de la secretaria
    # Habilidades que el cliente aceptó al configurarla por voz ({"citas": False}); lo que falta = activa.
    habilidades: dict[str, bool] = field(default_factory=dict)
    configurada: bool = False   # False = la próxima vez que el jefe llame, entra en modo configuración
    dni: str = ""               # una sola prueba gratis por doctor (nombre + DNI)
    pagado_hasta: str = ""      # AAAA-MM-DD: hasta cuándo cubre su último pago por Yape
    ultimo_cobro: str = ""      # AAAA-MM-DD del último aviso de pago (o de fin de prueba) enviado
    ultimo_pago: dict = field(default_factory=dict)   # {"monto": 75.9, "recarga": ""}: para la tarjeta de confirmación
    vendedor: str = ""
    referido_por: str = ""      # cliente_id de quien lo recomendó (referidos.py); sin vendedor
    regalo_pendiente: dict = field(default_factory=dict)   # {"dia": AAAA-MM-DD, "amigo": "Rosa Díaz"}: beso/rosa virtual          # código del vendedor que lo afilió (comisiones.py)
    # Guion aprobado (Héctor 16-dic 03:58)
    recados_whatsapp: bool = False   # True: el recado se manda de inmediato por WhatsApp; False: cuando llame
    robots: str = "colgar"           # "colgar" | "buzon": qué hacer con bots y llamadas grabadas
    aviso_minutos: dict = field(default_factory=dict)   # {"llamar": 10, "compromiso": 60} si pidió otros tiempos
    perfil: dict = field(default_factory=dict)          # triaje: {"vehiculo": bool, "hijos": bool, "independiente": bool}
    modo_recordatorios: str = ""     # "ahora" | "pocos" (un bloque cada mañana)
    bloques_pendientes: list[str] = field(default_factory=list)
    bloque_preguntado: dict = field(default_factory=dict)
    recordatorios_no_aplica: list[str] = field(default_factory=list)
    # Héctor 16-dic 04:08: atiende de 8 AM a 6 PM; fuera de ese horario o «estoy de vacaciones» → buzón (toma el
    # recado y lo agenda igual; emergencias: timbre + WhatsApp). Se apaga con habilidades["horario"] = False.
    horario_atencion: str = "08:00-18:00"
    vacaciones_hasta: str = ""  # "" = trabajando; "si" = hasta que diga «ya volví»; "AAAA-MM-DD" = vuelve ese día
    cambio_pendiente: str = ""  # «cambia la regla de los bancos» → espera cómo la quiere
    # Pagar → código → activar → 7 días para desafiliarse con devolución (activacion.py, Héctor 25-dic)
    por_activar: dict = field(default_factory=dict)     # {"plan","monto","meses","fecha","huella"}: pagó y falta activar
    inscripcion: str = ""       # ISO: cuándo pagó su activación asistida; "" = la debe. No se devuelve ni se cobra dos veces
    activada: str = ""          # ISO: cuándo escribió su código (la última vez)
    garantia_hasta: str = ""    # ISO: hasta cuándo puede desafiliarse y recibir su mes
    garantia_monto: float = 0.0 # lo que se le devuelve: los meses y recargas pagados hasta ese día, sin la activación asistida
    primer_periodo: str = ""    # ISO: inicio del tramo 7 + 30 días (un solo paquete de minutos)
    aceptaciones: list[dict] = field(default_factory=list)   # [{"version","fecha","medio"}] de los documentos legales (legal.py)
    desafiliacion: dict = field(default_factory=dict)   # {"fecha","motivo","devolucion","devuelto","venta"} o {"hasta"}
    # Sin servicio 30 días → se borra todo, con aviso 7 días antes (cuenta.py)
    sin_servicio_desde: str = ""   # AAAA-MM-DD
    borrado_avisado: str = ""      # AAAA-MM-DD
    prueba_desde: str = ""      # ISO: cuándo empezó la prueba gratis (vence a los PLANES["prueba"]["dias"])
    hora_agenda: str = "09:00"   # WhatsApp con todo lo que tiene que hacer hoy (Héctor: 9 de la mañana)
    hora_resumen: str = "20:00"  # WhatsApp con todo lo que pasó en el día

    def no_disponible(self, ahora: datetime) -> str:
        """'' = atiende la secretaria; 'vacaciones' o 'fuera_de_horario' = va al buzón (toma el recado)."""
        if self.vacaciones_hasta:
            if self.vacaciones_hasta == "si" or ahora.date().isoformat() < self.vacaciones_hasta:
                return "vacaciones"
        if not self.activa("horario"):
            return ""
        try:
            ini, fin = (x.strip() for x in self.horario_atencion.split("-"))
        except ValueError:
            return ""
        return "" if ini <= ahora.strftime("%H:%M") < fin else "fuera_de_horario"

    def tramos(self, dia_semana: int) -> list[Tramo]:
        return [Tramo.de_texto(t) for t in self.horario.get(DIAS[dia_semana], [])]

    @property
    def minutos_plan(self) -> int:
        return PLANES.get(self.plan, PLANES[PLAN_POR_DEFECTO])["minutos"]

    def prueba_vencida(self, ahora: datetime) -> bool:
        p = PLANES.get(self.plan, {})
        if not p.get("prueba") or not self.prueba_desde:
            return False
        return ahora >= datetime.fromisoformat(self.prueba_desde) + timedelta(days=p["dias"])

    def activa(self, habilidad: str) -> bool:
        # lo que cuesta mensajes a terceros sin que él lo pida queda apagado hasta que diga sí
        return self.habilidades.get(habilidad, habilidad not in APAGADAS_POR_DEFECTO)

    def tiene(self, producto: str) -> bool:
        return producto in self.productos


@dataclass
class Recado:
    """"Cuando llame la señora Carmen, dile que su sentencia sale el martes"."""
    id: str
    cliente_id: str
    para_nombre: str            # "señora Carmen"
    texto: str                  # "su sentencia sale el martes"
    para_numero: str = ""       # normalizado; "" = se reconoce por nombre + clave
    clave: str = ""             # pregunta de control si llama de otro número
    vence: datetime | None = None
    entregado: datetime | None = None
    creado: datetime | None = None

    @property
    def pendiente(self) -> bool:
        return self.entregado is None


@dataclass
class Cita:
    cliente_id: str
    inicio: datetime
    fin: datetime
    nombre: str
    telefono: str = ""
    motivo: str = ""
    id: str = ""


APAGADAS_POR_DEFECTO = {"responder_al_toque", "leer_documentos"}   # leer_documentos: Héctor 19-dic


def una_cita(ficha: "Ficha") -> str:
    """Según el rubro (guion de Héctor): una cita, una sesión, una reunión, un pedido, un compromiso."""
    from .guion import vocab
    return vocab(ficha).una


# Cuánto antes se avisa cada tipo de pendiente (Héctor 15-dic): una llamada se hace en 10 minutos;
# ir a un lugar necesita una hora por el tráfico.
AVISO_ANTES_MIN = {"llamar": 10, "ir": 60, "hacer": 60}   # Héctor: llamadas 10 min, compromisos 1 hora


@dataclass
class Tarea:
    """Algo que el PROFESIONAL tiene que hacer: "llamar a Carmen Suárez el viernes a las 3 de la tarde"."""
    cliente_id: str
    texto: str
    fecha: date
    contacto: str = ""
    numero: str = ""
    hecha: bool = False
    id: str = ""
    hora: str = ""        # "15:00"; vacío = en algún momento del día
    tipo: str = "llamar"  # llamar | ir | hacer
    lugar: str = ""       # "Vivaldi de Miraflores"
    avisado: bool = False

    @property
    def avisar_min(self) -> int:
        return AVISO_ANTES_MIN.get(self.tipo, 30)

    def momento(self) -> datetime | None:
        if not self.hora:
            return None
        from zoneinfo import ZoneInfo
        return datetime.combine(self.fecha, time.fromisoformat(self.hora), ZoneInfo("America/Lima"))


@dataclass
class LlamadaDia:
    """Una línea del resumen diario."""
    cliente_id: str
    hora: datetime
    numero: str
    accion: str          # directo | secretaria | buzon | spam | jefe
    nombre: str = ""
    detalle: str = ""    # "dejó mensaje: ...", "recado entregado: ...", "cita martes 3 pm"
    urgente: bool = False
    segundos: int = 0    # segundos descontados del plan por esta llamada (0 = sin costo)
