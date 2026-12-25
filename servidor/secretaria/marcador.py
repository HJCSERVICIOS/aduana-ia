"""La central MARCA (Héctor 25-dic: «si la secretaria necesita timbrar al jefe en una emergencia o devolver una
llamada, debe funcionar»).

Tres casos llegan aquí desde `salida.armar()` con rol «central»:
  - secretaria_timbrazo (8, 9 y 10 am): suena el celular del jefe unos segundos; si contesta, ella le dice
    «comuníquese conmigo por WhatsApp…».
  - emergencia (timbrazo n=0): suena su celular y, si contesta, ella le dice que hay una emergencia y que
    revise su WhatsApp.
  - secretaria_devolver_llamada («llámala y dile que…»): la central llama a esa persona de parte del jefe y
    le dice el mensaje (dos veces, por si no oyó bien). Si contesta, el recado queda entregado.

Cómo: se graba la frase con la voz Piper de su secretaria (8 kHz) y se deja un «call file» de Asterisk en
/srv/salientes (= /var/spool/asterisk/outgoing). Asterisk marca por la troncal ([salida-central]).

Seguros:
  - Solo números del Perú (celular 9XXXXXXXX o fijo de Lima 01XXXXXXX). Nunca larga distancia ni especiales.
  - Tope por cliente al día y uno por número cada 10 min (no se puede usar la central para acosar a nadie).
  - Sin troncal (TRONCAL_USUARIO vacío) no marca nada. Con SECRETARIA_MARCAR_PRUEBA=robot todas las llamadas
    van al robot de pruebas, jamás a un celular real.
"""

from __future__ import annotations

import os
import re
import time
import uuid

from loguru import logger

CARPETA_LLAMADAS = os.getenv("SECRETARIA_LLAMADAS_DIR", "/srv/llamadas")
# Asterisk toma TODO archivo que aparezca en salientes/ (también los a medio escribir): se escribe en tmp/
# (mismo montaje, para que el cambio de carpeta sea instantáneo) y recién ahí se mueve.
CARPETA_SALIENTES = os.path.join(CARPETA_LLAMADAS, "salientes")
CARPETA_TMP = os.path.join(CARPETA_LLAMADAS, "tmp")
CARPETA_FRASES = os.path.join(os.getenv("SECRETARIA_ANUNCIOS_DIR", "/srv/anuncios"), "marcar")
TOPE_DIA = int(os.getenv("SECRETARIA_MARCAR_TOPE_DIA", "15"))
ESPACIO_MISMO_NUMERO_S = 600
EMERGENCIAS_HORA = 6     # timbrazos de emergencia por cliente: que nadie lo despierte 50 veces (el WhatsApp llega igual)
TIMBRE_DEVOLVER_S = 30
ID_VALIDO = re.compile(r"^[0-9a-f]{12}$")

PENDIENTES: dict[str, dict] = {}     # id → {cliente_id, numero, evento, recado_id, estado, creado}
_EMERGENCIAS: dict[str, list[float]] = {}
_HISTORIAL: list[tuple[float, str, str]] = []   # (cuándo, cliente, número)


def numero_peruano(numero: str) -> str:
    d = re.sub(r"\D", "", numero or "")
    if d.startswith("51") and len(d) == 11:
        d = d[2:]
    if re.fullmatch(r"9\d{8}", d) or re.fullmatch(r"01\d{7}", d):
        return d
    return ""


def frase(e) -> str:
    d = e.datos
    if d.get("emergencia"):
        quien = d.get("nombre") or "alguien"
        return (f"Le habla su secretaria. Es una posible emergencia: llamó {quien}"
                + (f" y dice: {d.get('motivo')}" if d.get("motivo") else "")
                + ". Le dejé todos los datos en su WhatsApp. Revíselo, por favor.")
    if e.evento == "secretaria_timbrazo":
        return d.get("si_contesta") or "Le habla su secretaria. Por favor, escríbame «hola» al WhatsApp."
    return d.get("dice", "")


class Marcador:
    def __init__(self, libreta=None, sintetizar_fn=None, troncal: bool | None = None, prueba: str | None = None):
        self.libreta = libreta
        self.sintetizar_fn = sintetizar_fn
        self.troncal = bool(os.getenv("TRONCAL_USUARIO")) if troncal is None else troncal
        self.prueba = os.getenv("SECRETARIA_MARCAR_PRUEBA", "") if prueba is None else prueba

    def _permitido(self, cliente: str, numero: str, ahora: float) -> str:
        """'' si se puede marcar; si no, el motivo."""
        _HISTORIAL[:] = [h for h in _HISTORIAL if ahora - h[0] < 86400]
        if sum(1 for h in _HISTORIAL if h[1] == cliente) >= TOPE_DIA:
            return "tope del día"
        if any(h[2] == numero and ahora - h[0] < ESPACIO_MISMO_NUMERO_S for h in _HISTORIAL):
            return "ya se marcó a ese número hace menos de 10 min"
        return ""

    async def marcar(self, e) -> str:
        """Deja la llamada lista para Asterisk. Devuelve el id, o '' si no se marcó (queda en el log)."""
        cliente = e.datos.get("cliente_id", "")
        numero = numero_peruano(e.para)
        if not numero:
            logger.warning(f"Central: {e.evento} a un número que no es del Perú o está vacío; no marco")
            return ""
        if not self.troncal and self.prueba != "robot":
            logger.info(f"Central sin troncal: {e.evento} a ...{numero[-3:]} queda sin marcar")
            return ""
        ahora = time.time()
        es_emergencia = bool(e.datos.get("emergencia"))
        if es_emergencia:
            hechas = [h for h in _EMERGENCIAS.get(cliente, []) if ahora - h < 3600]
            motivo = "muchas emergencias en una hora" if len(hechas) >= EMERGENCIAS_HORA else ""
            _EMERGENCIAS[cliente] = hechas + ([] if motivo else [ahora])
        else:
            motivo = self._permitido(cliente, numero, ahora)
        if motivo:
            logger.warning(f"Central: no marco a ...{numero[-3:]} ({motivo})")
            return ""
        texto = frase(e)
        if not texto:
            return ""
        ident = uuid.uuid4().hex[:12]
        voz = ""
        if self.libreta is not None and cliente:
            f = await self.libreta.ficha(cliente)
            if f:
                from . import asistente
                voz = asistente.voz_piper(f)
        if not voz:
            from .aviso_voz import VOZ_PIPER
            voz = VOZ_PIPER
        os.makedirs(CARPETA_FRASES, exist_ok=True)
        wav = os.path.join(CARPETA_FRASES, ident + ".wav")
        from .buzon import _piper_8k
        if not await (self.sintetizar_fn or _piper_8k)(texto, voz, wav):
            logger.error(f"Central: no pude grabar la frase de {e.evento}; no marco")
            return ""
        _HISTORIAL.append((ahora, cliente, numero))
        destino = f"robot{numero}" if self.prueba == "robot" else numero
        timbre = int(e.datos.get("segundos") or 0) if e.evento == "secretaria_timbrazo" else TIMBRE_DEVOLVER_S
        timbre = timbre if not es_emergencia else 40
        timbre = max(timbre, 8)
        PENDIENTES[ident] = {"cliente_id": cliente, "numero": numero, "evento": e.evento, "estado": "marcando",
                             "recado_id": e.datos.get("recado_id", ""), "creado": ahora, "texto": texto}
        escribir_call_file(ident, destino, timbre)
        logger.info(f"Central marca ({e.evento}) a ...{numero[-3:]} [{ident}]")
        return ident


def escribir_call_file(ident: str, destino: str, timbre: int) -> str:
    """Archivo que Asterisk toma de su carpeta outgoing. Se escribe aparte y se mueve (Asterisk lo lee entero)."""
    os.makedirs(CARPETA_SALIENTES, exist_ok=True)
    os.makedirs(CARPETA_TMP, exist_ok=True)
    contenido = (f"Channel: Local/{destino}@salida-central\n"
                 f"CallerID: \"Mi Secretaria\" <{os.getenv('SECRETARIA_NUMERO') or os.getenv('NUMERO_ADUANA', '')}>\n"
                 "MaxRetries: 0\n"
                 f"WaitTime: {timbre + 5}\n"
                 "Context: secretaria-saliente\nExtension: s\nPriority: 1\n"
                 f"Setvar: __MARCAR_ID={ident}\n"
                 f"Setvar: __MARCAR_TIMBRE={timbre}\n"
                 "Archive: no\n")
    tmp = os.path.join(CARPETA_TMP, f"{ident}.call")
    with open(tmp, "w") as fh:
        fh.write(contenido)
    os.chmod(tmp, 0o666)
    final = os.path.join(CARPETA_SALIENTES, f"{ident}.call")
    os.replace(tmp, final)
    return final


async def resultado(libreta, ident: str, estado: str) -> str:
    """Asterisk cuenta cómo terminó. Si contestó la persona a quien había que devolver la llamada, el recado
    queda entregado."""
    p = PENDIENTES.get(ident) if ID_VALIDO.match(ident or "") else None
    if not p:
        return ""
    p["estado"] = estado.lower()
    if estado.upper() == "ANSWER" and p.get("recado_id") and libreta is not None:
        await libreta.marcar_entregado(p["recado_id"])
    if p["estado"] != "answer":   # no contestó: la frase ya no sirve
        _borrar_frase(ident)
    return p["estado"]


def _borrar_frase(ident: str):
    try:
        os.remove(os.path.join(CARPETA_FRASES, ident + ".wav"))
    except OSError:
        pass
