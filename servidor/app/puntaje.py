"""Motor de puntaje (0-100) de Aduana IA.

Recibe las señales de una llamada (antes de contestar y durante la conversación)
y decide la acción. Es determinista y no depende de la IA: la IA solo reporta lo
que escuchó; este módulo decide. Los pesos están juntos en PESOS para ajustarlos.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class Accion(StrEnum):
    TRANSFERIR = "transferir"      # pasa directo al titular
    SALA_ESPERA = "sala_espera"    # se consulta al titular por WhatsApp
    BUZON = "buzon"                # la IA toma el mensaje
    ESCUDO = "escudo"              # cobranza: respuesta seria, se registra y cuelga
    PIRATA = "pirata"              # troleo con personaje
    COLGAR = "colgar"              # despedida corta y corte


class Categoria(StrEnum):
    PERSONAL = "personal"
    CLIENTE = "cliente"
    PROVEEDOR = "proveedor"
    COBRANZA = "cobranza"
    VENTA = "venta"
    ENCUESTA = "encuesta"
    ESTAFA = "estafa"
    DESCONOCIDO = "desconocido"


CATEGORIAS_MOLESTAS = {Categoria.COBRANZA, Categoria.VENTA, Categoria.ENCUESTA, Categoria.ESTAFA}

# Pesos propuestos. Se ajustan con datos reales.
PESOS = {
    # Antes de contestar
    "reportes_1a2": 20,
    "reportes_3omas": 40,
    "velocidad_5": 15,          # llamó a 5+ usuarios distintos en la última hora
    "velocidad_10": 30,         # 10+ usuarios
    "vecinos_spam": 15,         # números consecutivos ya marcados como spam
    "reintentos_3": 15,         # 3+ llamadas hoy al mismo usuario
    "horario_prohibido": 15,    # art. 62 Código del Consumidor
    # Durante la llamada
    "silencio_marcador": 20,    # 1.2 s o más de silencio al contestar
    "nombre_formal": 10,        # "¿hablo con el señor ... ?" / "¿con el titular?"
    "pide_dni": 25,
    "eufemismo": 15,
    "prueba_fallida": 20,
    "prueba_aprobada": -25,
    "palabra_permitida": -30,
    "palabra_bloqueada": 30,
}

PESO_CATEGORIA = {
    Categoria.PERSONAL: -30,
    Categoria.CLIENTE: -30,
    Categoria.PROVEEDOR: -30,
    Categoria.DESCONOCIDO: 0,
    Categoria.ENCUESTA: 25,
    Categoria.COBRANZA: 35,
    Categoria.VENTA: 35,
    Categoria.ESTAFA: 50,
}

UMBRAL_SILENCIO_MS = 1200
CONFIANZA_MINIMA_TROLEO = 0.7


@dataclass
class ConfigUsuario:
    """Preferencias del titular (vienen de la app)."""

    trolear_cobranza: bool = True      # False = Modo Escudo serio para cobranzas
    trolear_spam: bool = True          # False = colgar sin trolear
    palabras_permitidas: list[str] = field(default_factory=list)
    palabras_bloqueadas: list[str] = field(default_factory=list)


@dataclass
class SenalesPrevias:
    """Lo que se sabe antes de contestar."""

    en_lista_blanca: bool = False
    en_lista_negra: bool = False
    reportes_spam: int = 0
    usuarios_distintos_ultima_hora: int = 0
    vecinos_spam: int = 0
    llamadas_hoy_al_usuario: int = 0
    horario_prohibido: bool = False
    visto_antes: bool = False


@dataclass
class SenalesConversacion:
    """Lo que la IA reporta durante la llamada."""

    categoria: Categoria = Categoria.DESCONOCIDO
    confianza: float = 0.0
    silencio_inicial_ms: int | None = None
    nombre_formal: bool = False
    pide_dni: bool = False
    eufemismo: bool = False
    prueba_conocimiento: str = "no_aplica"   # aprobada | fallida | no_aplica
    texto: str = ""                          # motivo/transcripción para buscar palabras


@dataclass
class Resultado:
    puntaje: int
    accion: Accion
    motivos: list[str]
    infraccion_horario: bool = False


def _contiene(texto: str, palabras: list[str]) -> bool:
    t = texto.lower()
    return any(p.strip().lower() in t for p in palabras if p.strip())


def puntaje_previo(previas: SenalesPrevias) -> tuple[int, list[str]]:
    """Puntaje antes de contestar (lo usa también el filtro de entrada)."""
    pts, motivos = 0, []
    if previas.reportes_spam >= 3:
        pts += PESOS["reportes_3omas"]; motivos.append(f"{previas.reportes_spam} reportes de spam")
    elif previas.reportes_spam >= 1:
        pts += PESOS["reportes_1a2"]; motivos.append(f"{previas.reportes_spam} reporte(s) de spam")
    if previas.usuarios_distintos_ultima_hora >= 10:
        pts += PESOS["velocidad_10"]; motivos.append("llamó a 10+ usuarios en 1 hora")
    elif previas.usuarios_distintos_ultima_hora >= 5:
        pts += PESOS["velocidad_5"]; motivos.append("llamó a 5+ usuarios en 1 hora")
    if previas.vecinos_spam >= 2:
        pts += PESOS["vecinos_spam"]; motivos.append("bloque de números con spam")
    if previas.llamadas_hoy_al_usuario >= 3:
        pts += PESOS["reintentos_3"]; motivos.append("insiste: 3+ llamadas hoy")
    if previas.horario_prohibido:
        pts += PESOS["horario_prohibido"]; motivos.append("horario prohibido para cobranza")
    return pts, motivos


def evaluar(previas: SenalesPrevias, conv: SenalesConversacion, cfg: ConfigUsuario) -> Resultado:
    """Calcula el puntaje total y la acción."""
    if previas.en_lista_negra:
        return Resultado(100, Accion.PIRATA if cfg.trolear_spam else Accion.COLGAR, ["en lista negra"])
    if previas.en_lista_blanca:
        return Resultado(0, Accion.TRANSFERIR, ["en lista blanca"])

    pts, motivos = puntaje_previo(previas)

    if conv.silencio_inicial_ms is not None and conv.silencio_inicial_ms >= UMBRAL_SILENCIO_MS:
        pts += PESOS["silencio_marcador"]; motivos.append(f"silencio de marcador {conv.silencio_inicial_ms} ms")
    if conv.nombre_formal:
        pts += PESOS["nombre_formal"]; motivos.append("pregunta por el titular con nombre completo")
    if conv.pide_dni:
        pts += PESOS["pide_dni"]; motivos.append("pide DNI o datos")
    if conv.eufemismo:
        pts += PESOS["eufemismo"]; motivos.append("usa eufemismos de cobranza/venta")
    if conv.prueba_conocimiento == "fallida":
        pts += PESOS["prueba_fallida"]; motivos.append("no supo dar datos concretos")
    elif conv.prueba_conocimiento == "aprobada":
        pts += PESOS["prueba_aprobada"]; motivos.append("dio datos concretos")
    if _contiene(conv.texto, cfg.palabras_permitidas):
        pts += PESOS["palabra_permitida"]; motivos.append("menciona palabra permitida")
    if _contiene(conv.texto, cfg.palabras_bloqueadas):
        pts += PESOS["palabra_bloqueada"]; motivos.append("menciona palabra bloqueada")

    pts += PESO_CATEGORIA[conv.categoria]
    motivos.append(f"categoría: {conv.categoria.value}")

    pts = max(0, min(100, pts))
    infraccion = previas.horario_prohibido and conv.categoria == Categoria.COBRANZA
    return Resultado(pts, _decidir(pts, conv, cfg), motivos, infraccion)


def _decidir(pts: int, conv: SenalesConversacion, cfg: ConfigUsuario) -> Accion:
    molesta_segura = conv.categoria in CATEGORIAS_MOLESTAS and conv.confianza >= CONFIANZA_MINIMA_TROLEO

    if pts <= 30:
        return Accion.TRANSFERIR
    if pts <= 60:
        return Accion.SALA_ESPERA
    # 61+: solo se trolea o se corta si la IA está segura de que es molesto.
    # Ante la duda, buzón: nunca perder una llamada legítima.
    if not molesta_segura:
        return Accion.BUZON
    if conv.categoria == Categoria.COBRANZA:
        return Accion.PIRATA if cfg.trolear_cobranza else Accion.ESCUDO
    return Accion.PIRATA if cfg.trolear_spam else Accion.COLGAR
