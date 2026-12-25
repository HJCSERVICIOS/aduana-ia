"""Abre una grabación cifrada para escucharla (en la VPS; usa GRABACIONES_CLAVE del entorno).

    docker compose run --rm -v "$PWD/herramientas:/srv/herramientas:ro" bot \\
        python -m herramientas.abrir_grabacion grabaciones/ID.wav.cif grabaciones/ID-abierta.wav

Borra la copia abierta al terminar: queda sin cifrar (igual se cifra sola en la siguiente limpieza).
"""

import sys
from pathlib import Path

from comun import grabaciones

if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    try:
        Path(sys.argv[2]).write_bytes(grabaciones.abrir(sys.argv[1]))
    except (OSError, ValueError) as e:
        raise SystemExit(f"No se pudo abrir: {e}")
    print("Lista:", sys.argv[2])
