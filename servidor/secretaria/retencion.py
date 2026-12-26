"""Borrado automático: nada personal se guarda más de lo necesario (Ley 29733, principio de proporcionalidad).

Una vez al día borra lo viejo de la base (función SQL secretaria_limpiar) y los audios del disco. Además, cada
5 minutos cifra los mensajes de voz que dejó Asterisk (él los graba sin cifrar): queda <nombre>.wav.c1.
Para escucharlos o transcribirlos: leer_audio(ruta)."""

from __future__ import annotations

import asyncio
import os
import re
import time
from datetime import datetime
from pathlib import Path

from loguru import logger

from . import cifrado
from .libreta import LIMA

DIAS_BUZON = 30         # mensajes de voz del buzón
DIAS_RECADOS = 30       # recados ya entregados o vencidos
DIAS_HISTORIA = 180     # llamadas, citas pasadas y pendientes hechos
DIAS_YAPES = 90         # avisos y capturas ya cruzados (el pago queda; esto es solo el cruce)
CADA_S = 300            # cada cuánto se cifran los mensajes de voz nuevos
QUIETO_S = 150          # el buzón graba máx. 120 s: pasado esto, Asterisk ya soltó el archivo
HORAS_AVISOS = 24       # notas de voz y frases de llamadas que ya se usaron
COPIA_S = 900           # copia .ogg de un mensaje del buzón, ya mandada por WhatsApp

CARPETA_BUZON = os.getenv("SECRETARIA_BUZON_DIR", "/srv/buzon")
_AUDIO_BUZON = re.compile(r"(?P<cliente>.+)-\d*-\d+\.(wav(\.c1)?|ogg)")   # <cliente>-<número>-<hora>.wav (extensions.conf)


def _borrar(archivos) -> int:
    n = 0
    for a in archivos:
        try:
            a.unlink()
            n += 1
        except OSError as e:
            logger.error(f"Secretaria: no se pudo borrar un audio ({type(e).__name__})")
    return n


def _viejos(carpeta: str, segundos: float, ahora: float):
    base = Path(carpeta)
    if not base.is_dir():
        return
    for a in base.iterdir():
        if a.is_file() and a.suffix in (".wav", ".ogg", ".c1", ".tmp") and ahora - a.stat().st_mtime > segundos:
            yield a


def audios_viejos(ahora: float | None = None) -> int:
    from .aviso_voz import CARPETA_AVISOS
    from .marcador import CARPETA_FRASES
    ahora = ahora or time.time()
    return _borrar([*_viejos(CARPETA_BUZON, DIAS_BUZON * 86400, ahora),
                    *_viejos(CARPETA_FRASES, HORAS_AVISOS * 3600, ahora),
                    *_viejos(CARPETA_AVISOS, HORAS_AVISOS * 3600, ahora)])


def cifrar_audios(ahora: float | None = None) -> int:
    """Primero se escribe el cifrado completo y recién se borra el original: un corte no pierde el mensaje."""
    if not cifrado.activo():
        return 0
    n = 0
    _borrar([a for a in _viejos(CARPETA_BUZON, COPIA_S, ahora or time.time()) if a.suffix == ".ogg"])
    for a in list(_viejos(CARPETA_BUZON, QUIETO_S, ahora or time.time())):
        if a.suffix != ".wav":
            continue
        try:
            hora = a.stat().st_mtime
            tmp, final = a.with_name(a.name + ".tmp"), a.with_name(a.name + ".c1")
            tmp.touch(mode=0o600)
            tmp.write_bytes(cifrado.cifrar_bytes(a.read_bytes()))
            os.utime(tmp, (hora, hora))     # conserva la fecha: de ella dependen los 30 días
            tmp.replace(final)
            a.unlink()
            n += 1
        except OSError as e:
            logger.error(f"Secretaria: no se pudo cifrar un mensaje de voz ({type(e).__name__})")
    return n


def leer_audio(ruta: str | Path) -> bytes:
    datos = Path(ruta).read_bytes()
    return cifrado.descifrar_bytes(datos) if str(ruta).endswith(".c1") else datos


def audios_de(cliente_id: str) -> list[Path]:
    """Los del buzón de ESTE cliente («medico-1» no incluye los de «medico-1-b»)."""
    base = Path(CARPETA_BUZON)
    if not base.is_dir():
        return []
    return [a for a in base.iterdir()
            if (m := _AUDIO_BUZON.fullmatch(a.name)) and m["cliente"] == cliente_id]


def borrar_audios_de(cliente_id: str) -> int:
    """Lanza OSError si alguno no se pudo borrar: no se le dice «borrado» a nadie si no es verdad."""
    from .buzon import saludos_de
    archivos = audios_de(cliente_id) + saludos_de(cliente_id)
    for a in archivos:
        a.unlink(missing_ok=True)
    return len(archivos)


async def limpiar(libreta, estado: dict | None = None) -> None:
    audios_viejos()
    await libreta.limpiar(DIAS_RECADOS, DIAS_HISTORIA, DIAS_YAPES)
    if estado is not None:
        from . import cuenta
        await cuenta.borrar_abandonadas(libreta, estado["accesos"], estado, datetime.now(LIMA))


async def programador(libreta, estado: dict):
    """Cifra los mensajes de voz cada 5 minutos; borra lo viejo al encender y luego cada 24 h."""
    proximo = 0.0
    while True:
        try:
            await asyncio.to_thread(cifrar_audios)
            if time.time() >= proximo:
                await limpiar(libreta, estado)
                proximo = time.time() + 86400
                logger.info(f"Secretaria: borrado automático hecho ({datetime.now():%d/%m %H:%M})")
        except Exception as e:
            logger.error(f"Secretaria: falló el borrado automático ({type(e).__name__})")
        await asyncio.sleep(CADA_S)
