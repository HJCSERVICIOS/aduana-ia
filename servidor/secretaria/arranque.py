"""Revisión antes de encender: con la base de datos conectada (clientes reales) la Secretaria NO arranca
si falta una clave o es débil. Mejor un arranque que falla con un mensaje claro que un servidor abierto."""

from __future__ import annotations

import os

from . import cifrado

MINIMO = 32   # caracteres de cada secreto


def problemas(config) -> list[str]:
    malos = []
    for nombre, valor in (("API_TOKEN", config.api_token), ("APP_PIMIENTA", config.app_pimienta),
                          ("YAPE_TOKEN", config.yape_token)):
        if len(valor or "") < MINIMO:
            malos.append(f"{nombre}: falta o tiene menos de {MINIMO} caracteres (openssl rand -hex 32)")
    if config.api_token and config.api_token in (config.yape_token, config.app_pimienta):
        malos.append("API_TOKEN, YAPE_TOKEN y APP_PIMIENTA deben ser distintos")
    if not cifrado.activo():
        malos.append("SECRETARIA_CLAVE_DATOS: falta (cifra recados, citas y DNI)")
    elif not cifrado.clave_valida():
        malos.append("SECRETARIA_CLAVE_DATOS: no es una clave Fernet válida")
    if os.getenv("CLAVE_PRUEBA", "").strip():
        malos.append("CLAVE_PRUEBA: es de las llamadas de ensayo; bórrela y vuelva a correr armar_asterisk.py")
    return malos


def exigir(config, libreta) -> None:
    """Con la libreta en memoria (ensayos) no exige nada; con la base de verdad, todo."""
    from .libreta import LibretaSupabase
    if isinstance(libreta, LibretaSupabase) and (faltan := problemas(config)):
        raise SystemExit("La Secretaria no se enciende. Corrija en el .env:\n- " + "\n- ".join(faltan))
