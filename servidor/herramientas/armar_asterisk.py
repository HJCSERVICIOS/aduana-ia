"""Arma la configuración real de Asterisk a partir del .env.

Los archivos de asterisk/ son plantillas con huecos <ASI>. Este programa
llena los huecos con los datos del .env (número, clave de la troncal, IP...)
y deja el resultado en asterisk/generado/, que NO se sube a GitHub.
Así las claves viven solo en el .env de la VPS.

Uso (en la VPS, dentro de servidor/):
    python3 herramientas/armar_asterisk.py            # revisa y arma
    python3 herramientas/armar_asterisk.py --revisar  # solo dice qué falta
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
PLANTILLAS = BASE / "asterisk"
SALIDA = PLANTILLAS / "generado"
ARCHIVOS = ("pjsip.conf", "extensions.conf", "rtp.conf", "logger.conf")

# hueco en la plantilla -> variable del .env
HUECOS = {
    "IP_PUBLICA_VPS": "IP_PUBLICA",
    "HOST_PROVEEDOR": "TRONCAL_HOST",
    "USUARIO_TRONCAL": "TRONCAL_USUARIO",
    "CLAVE_TRONCAL": "TRONCAL_CLAVE",
    "CLAVE_BOT": "SIP_PASSWORD",
    "CELULAR_TITULAR": "MOVIL_TITULAR",
    "NUMERO_ADUANA": "NUMERO_ADUANA",
    "CLAVE_PRUEBA": "CLAVE_PRUEBA",
    "NUMERO_SECRETARIA": "SECRETARIA_NUMERO",
}
# Variables que pueden faltar: valor que va en la plantilla si están vacías.
OPCIONALES = {"SECRETARIA_NUMERO": "ninguno"}
SECRETOS = {"TRONCAL_CLAVE", "SIP_PASSWORD", "CLAVE_PRUEBA"}
# Bloques opcionales "; >>> nombre" ... "; <<< nombre" y sus variables.
BLOQUES = {
    "troncal": ("TRONCAL_HOST", "TRONCAL_USUARIO", "TRONCAL_CLAVE"),
    "prueba": ("CLAVE_PRUEBA",),
}
MIN_CLAVE_PRUEBA = 20
HUECO = re.compile(r"<([A-Z_]+)>")
SEGURO = re.compile(r"^[A-Za-z0-9.@_+\-:]+$")  # nada de ; [ ] ni espacios


def leer_env(ruta: Path) -> dict[str, str]:
    datos = {}
    if not ruta.is_file():
        return datos
    for linea in ruta.read_text().splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        k, v = linea.split("=", 1)
        datos[k.strip()] = v.strip().strip('"').strip("'")
    return datos


def activos(env: dict[str, str]) -> set[str]:
    """Troncal si hay usuario de troncal; prueba si hay clave de prueba."""
    act = set()
    if env.get("TRONCAL_USUARIO"):
        act.add("troncal")
    if env.get("CLAVE_PRUEBA"):
        act.add("prueba")
    return act


def requeridas(env: dict[str, str]) -> list[str]:
    fuera = {v for b, vs in BLOQUES.items() if b not in activos(env) for v in vs}
    return [v for v in HUECOS.values() if v not in fuera and v not in OPCIONALES]


def quitar_bloques(texto: str, env: dict[str, str]) -> str:
    for b in BLOQUES:
        if b not in activos(env):
            texto = re.sub(rf"; >>> {b}\b.*?; <<< {b}\n", "", texto, flags=re.S)
    return texto


def problemas(env: dict[str, str]) -> list[str]:
    malos = []
    if not activos(env):
        malos.append("falta TRONCAL_USUARIO (número real) o CLAVE_PRUEBA (modo prueba)")
    if env.get("CLAVE_PRUEBA") and len(env["CLAVE_PRUEBA"]) < MIN_CLAVE_PRUEBA:
        malos.append(f"CLAVE_PRUEBA debe tener al menos {MIN_CLAVE_PRUEBA} caracteres")
    for var in requeridas(env):
        v = env.get(var, "")
        if not v or v.startswith("cambia") or v.startswith("<"):
            malos.append(f"falta {var}")
        elif not SEGURO.match(v):
            malos.append(f"{var} tiene caracteres no permitidos (espacios, ; o corchetes)")
    for var in OPCIONALES:
        v = env.get(var, "")
        if v and not re.sub(r"[\s\-]", "", v).lstrip("+").isdigit():
            malos.append(f"{var} debe ser un número de teléfono (ej. 017654321)")
    return malos


def valor(env: dict[str, str], hueco: str) -> str:
    var = HUECOS[hueco]
    if var in OPCIONALES:
        # el número se escribe a gusto ("01 765-4321"); en Asterisk van solo las cifras
        return re.sub(r"\D", "", env.get(var, "")) or OPCIONALES[var]
    return env[var]


def armar(env: dict[str, str]) -> list[Path]:
    SALIDA.mkdir(exist_ok=True)
    # La carpeta solo la abre root en la VPS; los archivos los lee Asterisk
    # (corre como usuario "asterisk" dentro del contenedor).
    SALIDA.chmod(0o700)
    hechos = []
    for nombre in ARCHIVOS:
        texto = quitar_bloques((PLANTILLAS / nombre).read_text(), env)
        texto = HUECO.sub(lambda m: valor(env, m.group(1)) if m.group(1) in HUECOS else m.group(0), texto)
        sobra = HUECO.findall(texto)
        if sobra:
            raise SystemExit(f"{nombre}: huecos sin dato: {sorted(set(sobra))}")
        destino = SALIDA / nombre
        destino.write_text(texto)
        destino.chmod(0o644)
        hechos.append(destino)
    return hechos


def main(argv: list[str]) -> int:
    env = leer_env(BASE / ".env")
    malos = problemas(env)
    print("  Activo: " + (", ".join(sorted(activos(env))) or "nada"))
    for var in requeridas(env):
        estado = "FALTA" if any(m.startswith(f"falta {var}") or m.startswith(var) for m in malos) else "ok"
        valor = "(oculto)" if var in SECRETOS else env.get(var, "")
        print(f"  {var:16} {estado:6} {valor if estado == 'ok' else ''}")
    if malos:
        print("\nCompleta en el .env: " + "; ".join(malos))
        return 1
    if "--revisar" in argv:
        print("\nTodo listo para armar.")
        return 0
    for p in armar(env):
        print(f"  armado {p.relative_to(BASE)}")
    if not (BASE / "sonidos" / "aviso-grabacion.wav").is_file():
        print("\n  OJO: falta sonidos/aviso-grabacion.wav. Sin él, las llamadas se graban SIN avisar "
              "y no se cumple la cláusula 2 de los Términos.")
    if not (BASE / "sonidos" / "aviso-abuelos.wav").is_file():
        print("\n  Falta sonidos/aviso-abuelos.wav: los abuelitos usarán el aviso general.")
    print("\nListo. Reinicia Asterisk: docker compose up -d asterisk")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
