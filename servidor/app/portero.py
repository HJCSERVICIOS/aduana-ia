"""Portero de 0 a 6 segundos y biblioteca de los abuelitos grabados.

El portero vive en Asterisk (no gasta IA): contesta con un "¿aló?" grabado,
escucha cuánto tarda en hablar quien llama y le pregunta al servidor qué hacer.
Aquí está la decisión, para poder probarla:

- "pasar":   emergencias y lista blanca, directo al titular.
- "colgar":  nadie habla (robot o llamada muerta) o habla tarde, como el
             operador de un marcador predictivo. Es el 98 % de lo no deseado.
- "ia":      habla una persona enseguida: atiende el bot (recepción o troleo).
- "grabado": spam conocido y ya se gastaron los troleos con IA del mes:
             lo atienden los abuelitos con frases grabadas, costo cero.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

from .emergencias import es_emergencia

LIMA = ZoneInfo("America/Lima")

# Lo que mide el dialplan: milisegundos desde que terminó nuestro "¿aló?"
# hasta que se detectó una frase (BackgroundDetect salta tras `sil` ms de silencio).
SIL_MS = 300          # silencio que BackgroundDetect exige tras la frase
MIN_FRASE_MS = 200    # frase mínima que cuenta como voz
# Si la primera frase de quien llama termina después de esto, habló tarde: marcador
# predictivo (deja 2-3 s de silencio hasta conectar al operador). Una persona que llama
# de verdad dice "¿aló?" o "buenas" y hace su primera pausa antes de ~2,5 s.
# BackgroundDetect solo avisa al FIN de la primera frase, por eso el umbral es holgado.
MS_HABLO_TARDE = 4000
REPORTES_SPAM_TROLEO = 1      # con al menos esto, una persona que habla rápido igual se trolea

TOPE_TROLEOS_IA_MES = 15


@dataclass
class Medicion:
    hablo: bool
    ms_hasta_frase: int = 0  # desde el fin del "¿aló?" hasta el salto de BackgroundDetect

    @property
    def silencio_ms(self) -> int | None:
        """Silencio aproximado antes de que empezara a hablar."""
        if not self.hablo:
            return None
        return max(0, self.ms_hasta_frase - SIL_MS - MIN_FRASE_MS)


@dataclass
class Decision:
    accion: str  # pasar | colgar | ia | grabado (+ secretaria | buzon, ver secretaria/ruteo.py)
    motivo: str
    spam: bool = False  # el portero lo reconoció como spam (lo usa la Secretaria VIP)
    broma: bool = False  # contacto con broma aceptada por el suscriptor (ver bromas.py)


def decidir(numero: str, medicion: Medicion, *, emergencias: list[str], lista_blanca: list[str],
            lista_negra: list[str], reportes_spam: int, troleos_mes: int,
            tope: int = TOPE_TROLEOS_IA_MES, broma: bool = False, contacto: bool = False) -> Decision:
    """broma: el suscriptor aceptó la responsabilidad de trolear a este número.
    contacto: la app avisó que llama uno de sus contactos; sin broma aceptada no se trolea."""
    if es_emergencia(numero, emergencias):
        return Decision("pasar", "emergencia")
    if broma:
        if troleos_mes >= tope:
            return Decision("grabado", f"broma aceptada y tope de {tope} troleos IA alcanzado", broma=True)
        return Decision("ia", "broma a contacto, aceptada por el suscriptor", broma=True)
    if numero and numero in lista_blanca:
        return Decision("pasar", "lista blanca")
    if contacto:
        return Decision("ia", "contacto sin broma aceptada: recepción, nunca troleo")
    if not medicion.hablo:
        return Decision("colgar", "nadie habló en 6 s")
    if medicion.ms_hasta_frase >= MS_HABLO_TARDE:
        return Decision("colgar", f"habló tarde ({medicion.ms_hasta_frase} ms): marcador predictivo")
    spam = (numero and numero in lista_negra) or reportes_spam >= REPORTES_SPAM_TROLEO
    if spam:
        if troleos_mes >= tope:
            return Decision("grabado", f"spam conocido y tope de {tope} troleos IA alcanzado", spam=True)
        return Decision("ia", "spam conocido: troleo con IA", spam=True)
    return Decision("ia", "persona que habla enseguida: recepción")


# ---------- tope mensual de troleos con IA ----------

def mes_actual(ahora: datetime | None = None) -> str:
    return (ahora or datetime.now(LIMA)).strftime("%Y-%m")


@dataclass
class ContadorTroleos:
    """Troleos con IA por usuario y mes. En memoria; con varios servidores, Valkey."""
    _cuenta: dict[tuple[str, str], int] = field(default_factory=dict)

    def usados(self, usuario_id: str, mes: str | None = None) -> int:
        return self._cuenta.get((usuario_id, mes or mes_actual()), 0)

    def sumar(self, usuario_id: str, mes: str | None = None) -> int:
        k = (usuario_id, mes or mes_actual())
        self._cuenta[k] = self._cuenta.get(k, 0) + 1
        return self._cuenta[k]

    def queda(self, usuario_id: str, tope: int = TOPE_TROLEOS_IA_MES) -> bool:
        return self.usados(usuario_id) < tope


contador_troleos = ContadorTroleos()


# ---------- escenas de los abuelitos ----------
# Ids del guion (guion/guion.csv). Cada id es un archivo aduana/<id> en Asterisk.

ESCENAS = {
    "sobrina": ["e101", "e102", "e103", "e104", "e105"],
    "tele": ["e201", "e202", "e203", "e204"],
    "vaso": ["e301", "e302", "e303", "e304", "e305"],
    "cocina": ["e401", "e402", "e403"],
    "telefono": ["e601", "e602", "e603", "e604", "e605"],
    "preguntas": ["e701", "e702", "e703", "e704"],
    "bochinche": ["e801", "e802", "e803"],
}
OFRECIMIENTO = {  # frase según lo que vende quien llama
    "prestamo": "e501", "tarjeta": "e502", "premio": "e503",
    "encuesta": "e504", "seguro": "e505", "cobranza": "e506",
}
INTERRUPCIONES = ["i01", "i02", "i03", "i04", "i05", "i08", "i09"]
PAR_NO_ESTAMOS = ["i06", "i07"]
DESPEDIDAS = ["d01", "d02", "d03", "d04", "d05"]
SALUDOS = ["p01", "p02", "p03", "p04", "p05"]
CUELGUES = ["p08", "p09"]
PAUSA = "silencio-1s"


def armar_escena(tema: str = "", rnd: random.Random | None = None, escenas: int = 2) -> list[str]:
    """Lista de archivos a reproducir. Al azar para que los bots no hallen patrón."""
    r = rnd or random.Random()
    lista: list[str] = []
    if tema in OFRECIMIENTO:
        lista.append(OFRECIMIENTO[tema])
    for nombre in r.sample(sorted(ESCENAS), k=min(escenas, len(ESCENAS))):
        partes = list(ESCENAS[nombre])
        # Interrupción de fondo a ~3/4 de la escena, no siempre.
        if r.random() < 0.7:
            pos = max(1, round(len(partes) * 0.75))
            extra = PAR_NO_ESTAMOS if r.random() < 0.15 else [r.choice(INTERRUPCIONES)]
            partes[pos:pos] = extra
        lista += partes + [PAUSA]
    lista.append(r.choice(DESPEDIDAS))
    return lista


# Biblioteca YA GRABADA (voces aprobadas por Héctor, ElevenLabs): sonidos/f01..f40
# (locuras), j01a/j01b..j40a/j40b (chiste: pregunta y remate) y risa-final-a/b/c
# (la risa del final, al azar en cada llamada). Las escenas e*/i*/d* del guion
# todavía no tienen audio, así que la llamada grabada se arma con estas.
LOCURAS = [f"f{n:02d}" for n in range(1, 41)]
CHISTES = [(f"j{n:02d}a", f"j{n:02d}b") for n in range(1, 41)]
# Primera respuesta a quien se presentó ("¿Jorgito?", "¿quién le dio mi número?"...).
REACCIONES = ["p05", "p10", "p11", "p12"]
RISAS_FINALES = ["risa-final-a", "risa-final-b", "risa-final-c"]


def armar_escena_grabada(rnd: random.Random | None = None, locuras: int = 4) -> list[str]:
    """Llamada con los abuelitos grabados: locuras sueltas, un chiste y la risa final.
    Todo al azar para que los bots no hallen patrón."""
    r = rnd or random.Random()
    elegidas = r.sample(LOCURAS, k=locuras)
    pregunta, remate = r.choice(CHISTES)
    pos = r.randint(1, locuras - 1)
    lista = [r.choice(REACCIONES)] + elegidas[:pos] + [PAUSA, pregunta, PAUSA, remate] + elegidas[pos:]
    lista.append(r.choice(RISAS_FINALES))
    return lista


def para_playback(ids: list[str]) -> str:
    """Formato de Playback() de Asterisk: aduana/e101&aduana/e102..."""
    return "&".join(f"aduana/{i}" for i in ids)
