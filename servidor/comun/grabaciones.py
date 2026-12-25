"""Grabaciones cifradas en disco y borrado automático.

- Se cifran (AES + firma, Fernet) ANTES de tocar el disco, con GRABACIONES_CLAVE del .env.
  Quien copie la carpeta o entre al depósito de Supabase solo ve texto cifrado.
- Sin clave válida NO se guarda ninguna grabación: la llamada se atiende igual.
- Se borran solas: GRABACIONES_DIAS (30). La evidencia de cobranza en horario prohibido y los
  audios aprobados para Radio Chacota duran GRABACIONES_DIAS_EVIDENCIA (365).

Crear la clave (en la VPS, nunca por chat):
    python3 -c "import base64,os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
Para cambiarla: "nueva,vieja". Se cifra con la primera y se abre con cualquiera. Si se pierde la
clave, las grabaciones ya no se pueden abrir.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from loguru import logger

EXT = ".wav.cif"
TEMPORAL = "/dev/shm" if os.path.isdir("/dev/shm") else None  # memoria, no disco
DIA_S = 86400


def _dias(nombre: str, defecto: int) -> int:
    try:
        return max(1, int(os.getenv(nombre, "") or defecto))
    except ValueError:
        return defecto


def dias() -> int:
    return _dias("GRABACIONES_DIAS", 30)


def dias_evidencia() -> int:
    return _dias("GRABACIONES_DIAS_EVIDENCIA", 365)


def cifrador() -> MultiFernet | None:
    claves = [c.strip() for c in os.getenv("GRABACIONES_CLAVE", "").split(",") if c.strip()]
    try:
        return MultiFernet([Fernet(c) for c in claves]) if claves else None
    except ValueError:
        logger.error("GRABACIONES_CLAVE no es válida: no se guardarán grabaciones.")
        return None


def guardar(ruta: str | Path, datos: bytes) -> bool:
    """Escribe el audio cifrado. False si no hay clave (no se escribe nada)."""
    f = cifrador()
    if f is None:
        logger.error("Falta GRABACIONES_CLAVE: la grabación NO se guardó.")
        return False
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(ruta.name + ".tmp")
    fd = os.open(temporal, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as w:
        w.write(f.encrypt(datos))
    os.replace(temporal, ruta)
    return True


def abrir(ruta: str | Path) -> bytes:
    f = cifrador()
    if f is None:
        raise ValueError("Falta GRABACIONES_CLAVE")
    try:
        return f.decrypt(Path(ruta).read_bytes())
    except InvalidToken:
        raise ValueError("La grabación está dañada o se cifró con otra clave") from None


@contextmanager
def abierta(ruta: str | Path):
    """El audio descifrado como archivo temporal en memoria; desaparece al salir."""
    with tempfile.TemporaryDirectory(dir=TEMPORAL) as carpeta:
        destino = Path(carpeta) / "audio.wav"
        destino.write_bytes(abrir(ruta))
        yield destino


def cifrar_sueltas(carpeta: str | Path) -> int:
    """Grabaciones viejas que quedaron sin cifrar: se cifran y se borra el original."""
    if cifrador() is None:
        return 0
    hechas = 0
    for wav in Path(carpeta).rglob("*.wav"):
        if wav.is_symlink():
            continue
        destino = wav.with_name(wav.name + ".cif")
        # La fecha original se conserva: de ella depende cuándo se borra.
        fecha = wav.stat().st_mtime
        if guardar(destino, wav.read_bytes()):
            os.utime(destino, (fecha, fecha))
            wav.unlink()
            hechas += 1
    return hechas


def borrar_viejas(carpeta: str | Path, dias_: int, ahora: float | None = None) -> int:
    """Borra archivos (o carpetas de revisión) más viejos que dias_. Solo mira el primer nivel."""
    limite = (ahora or time.time()) - dias_ * DIA_S
    borradas = 0
    carpeta = Path(carpeta)
    if not carpeta.is_dir():
        return 0
    for x in carpeta.iterdir():
        if x.is_symlink() or x.lstat().st_mtime >= limite:
            continue
        if x.is_dir():
            shutil.rmtree(x)
        elif x.name.endswith((".wav", EXT, ".tmp")):
            x.unlink()
        else:
            continue
        borradas += 1
    return borradas
