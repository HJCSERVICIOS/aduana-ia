"""Cifrado de los datos delicados de Secretaria VIP antes de guardarlos en la base.

Los recados de un abogado o un médico son datos sensibles (Ley 29733). Supabase ya cifra el disco, pero
quien robe la llave de la base, una copia de respaldo o la cuenta del panel los leería. Con esto solo ve
texto cifrado: la clave vive en el .env del servidor y nunca en la base.

SECRETARIA_CLAVE_DATOS: una o más claves Fernet separadas por coma. Se cifra con la primera y se descifra
con cualquiera, así se puede cambiar de clave sin perder lo guardado (la nueva va primero).
    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
SI SE PIERDE LA CLAVE, LO CIFRADO NO SE RECUPERA: guardar una copia en el gestor de claves.

El DNI va cifrado y, aparte, su huella HMAC (dni_huella): sirve para saber si un DNI ya se registró sin
poder leerlo.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

MARCA = "c1:"          # así empieza todo lo cifrado; lo que no la tiene se lee tal cual
CAMPO_JSON = "_c1"     # en columnas jsonb: {"_c1": "gAAAA..."}

# Columnas de texto y columnas jsonb que se cifran, por tabla. Solo las que NO se usan para filtrar en la base.
TEXTO = {
    "secretaria_clientes": ("dni", "clave_jefe", "aviso_del_dia", "cambio_pendiente"),
    "secretaria_recados": ("para_nombre", "para_numero", "clave", "texto"),
    "secretaria_citas": ("nombre", "telefono", "motivo"),
    "secretaria_llamadas": ("numero", "nombre", "detalle"),
    "secretaria_tareas": ("texto", "contacto", "numero", "lugar"),
}
JSON = {
    "secretaria_clientes": ("pase_directo", "por_responder", "por_confirmar", "contactos", "pagos_mes",
                            "respuestas_empresa", "ofrecer_pago", "cumpleanos", "perfil"),
}


class DatosIlegibles(RuntimeError):
    """Hay un dato cifrado que ninguna clave abre: falta la clave correcta en SECRETARIA_CLAVE_DATOS."""


@lru_cache(maxsize=4)
def _armar(claves: str) -> tuple[MultiFernet, bytes]:
    lista = [c.strip() for c in claves.split(",") if c.strip()]
    # La huella usa la ÚLTIMA clave (la más antigua): no cambia al agregar una nueva adelante.
    return MultiFernet([Fernet(c.encode()) for c in lista]), hashlib.sha256(b"huella:" + lista[-1].encode()).digest()


def _claves() -> str:
    return os.getenv("SECRETARIA_CLAVE_DATOS", "").strip()


def activo() -> bool:
    return bool(_claves())


def clave_valida() -> bool:
    try:
        _armar(_claves())
        return True
    except (ValueError, IndexError):
        return False


def huella(texto: str) -> str:
    """Huella para buscar sin leer. '' si no hay texto o no hay clave."""
    if not texto or not activo():
        return ""
    return hmac.new(_armar(_claves())[1], texto.encode(), hashlib.sha256).hexdigest()


def cifrar(texto: str) -> str:
    if not texto or not activo() or texto.startswith(MARCA):
        return texto
    return MARCA + _armar(_claves())[0].encrypt(texto.encode()).decode()


def descifrar(texto):
    if not isinstance(texto, str) or not texto.startswith(MARCA):
        return texto
    try:
        return _armar(_claves())[0].decrypt(texto[len(MARCA):].encode()).decode()
    except (InvalidToken, ValueError, IndexError) as e:
        raise DatosIlegibles("dato cifrado con otra clave") from e


def cifrar_bytes(datos: bytes) -> bytes:
    return _armar(_claves())[0].encrypt(datos)


def descifrar_bytes(datos: bytes) -> bytes:
    try:
        return _armar(_claves())[0].decrypt(datos)
    except (InvalidToken, ValueError, IndexError) as e:
        raise DatosIlegibles("audio cifrado con otra clave") from e


def cifrar_fila(tabla: str, fila: dict) -> dict:
    """Copia de la fila lista para la base. Sin SECRETARIA_CLAVE_DATOS queda igual (solo desarrollo)."""
    if not activo():
        return fila
    f = dict(fila)
    if tabla == "secretaria_clientes" and "dni" in f:
        f["dni_huella"] = huella(descifrar(f["dni"] or ""))
    for k in TEXTO.get(tabla, ()):
        if f.get(k):
            f[k] = cifrar(f[k])
    for k in JSON.get(tabla, ()):
        if f.get(k) and not (isinstance(f[k], dict) and CAMPO_JSON in f[k]):
            f[k] = {CAMPO_JSON: cifrar(json.dumps(f[k], ensure_ascii=False))}
    return f


def descifrar_fila(tabla: str, fila: dict) -> dict:
    f = dict(fila)
    for k in TEXTO.get(tabla, ()):
        if k in f:
            f[k] = descifrar(f[k])
    for k in JSON.get(tabla, ()):
        if isinstance(f.get(k), dict) and CAMPO_JSON in f[k]:
            f[k] = json.loads(descifrar(f[k][CAMPO_JSON]))
    return f


def filtros(tabla: str, f: dict) -> dict:
    """Buscar por DNI: en la base está cifrado, se busca por su huella."""
    if activo() and tabla == "secretaria_clientes" and str(f.get("dni", "")).startswith("eq."):
        f = dict(f)
        f["dni_huella"] = "eq." + huella(f.pop("dni")[3:])
    return f
