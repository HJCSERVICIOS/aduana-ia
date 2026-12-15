"""Genera la biblioteca de audios de los abuelitos a partir de guion/guion.csv.

Se corre UNA vez (y cada vez que cambie el guion), nunca durante las llamadas:
el costo de voz por llamada queda en cero porque Asterisk solo reproduce
archivos (Playback).

Uso:
    python -m herramientas.generar_voces --listar
    INWORLD_API_KEY=... VOZ_TEOFILO=<voiceId> VOZ_CHELA=<voiceId> \
        python -m herramientas.generar_voces --motor inworld
    python -m herramientas.generar_voces --motor archivos --desde grabaciones_humanas/

Motores:
- inworld:  Inworld TTS (https://api.inworld.ai/tts/v1/voice). Las voces se diseñan
            una vez en su portal y se pasan sus voiceId.
- archivos: grabaciones hechas por personas (o por OpenVoice), un archivo <id>.wav
            o .mp3 por frase en la carpeta --desde.

Todo sale en sonidos/<id>.wav: mono, 8 kHz, 16 bits (lo que Asterisk reproduce
sin convertir). Las frases con efecto "lejos" se pasan por un filtro para que
suenen de fondo, como el otro abuelito gritando desde la cocina.
"""

from __future__ import annotations

import argparse
import base64
import csv
import json
import os
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
GUION = RAIZ / "guion" / "guion.csv"
SALIDA = RAIZ / "sonidos"

# Voz de fondo: sin graves ni agudos, más baja y con un poco de eco de cuarto.
FILTRO_LEJOS = "highpass=f=300,lowpass=f=2400,volume=0.45,aecho=0.8:0.6:40:0.25"


def leer_guion(ruta: Path = GUION) -> list[dict]:
    with open(ruta, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def convertir(origen: Path, destino: Path, lejos: bool) -> None:
    filtros = ["-af", FILTRO_LEJOS] if lejos else []
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(origen), *filtros,
         "-ac", "1", "-ar", "8000", "-sample_fmt", "s16", str(destino)],
        check=True,
    )


def sintetizar_inworld(texto: str, voz: str, clave: str, modelo: str) -> bytes:
    cuerpo = json.dumps({
        "text": texto,
        "voiceId": voz,
        "modelId": modelo,
        "audioConfig": {"audioEncoding": "LINEAR16", "sampleRateHertz": 24000},
    }).encode()
    pedido = urllib.request.Request(
        "https://api.inworld.ai/tts/v1/voice", data=cuerpo, method="POST",
        headers={"Authorization": f"Basic {clave}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(pedido, timeout=60) as r:
        return base64.b64decode(json.load(r)["audioContent"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--motor", choices=["inworld", "archivos"])
    ap.add_argument("--desde", type=Path, help="carpeta con <id>.wav/.mp3 (motor archivos)")
    ap.add_argument("--solo", nargs="*", default=[], help="generar solo estos ids")
    ap.add_argument("--listar", action="store_true", help="mostrar el guion y qué audios faltan")
    a = ap.parse_args(argv)

    filas = [f for f in leer_guion() if not a.solo or f["id"] in a.solo]
    SALIDA.mkdir(exist_ok=True)

    if a.listar or not a.motor:
        faltan = [f["id"] for f in filas if not (SALIDA / f"{f['id']}.wav").exists()]
        for f in filas:
            marca = " " if (SALIDA / f"{f['id']}.wav").exists() else "✗"
            print(f"{marca} {f['id']:<5} {f['quien']:<8} {f['frase']}")
        print(f"\n{len(filas)} frases, faltan {len(faltan)} audios.")
        return 0

    if a.motor == "inworld":
        clave = os.environ.get("INWORLD_API_KEY", "")
        voces = {"teofilo": os.environ.get("VOZ_TEOFILO", ""), "chela": os.environ.get("VOZ_CHELA", "")}
        modelo = os.environ.get("INWORLD_MODELO", "inworld-tts-2")
        if not clave or not all(voces.values()):
            print("Faltan INWORLD_API_KEY, VOZ_TEOFILO o VOZ_CHELA.", file=sys.stderr)
            return 2
    elif not a.desde:
        print("Con --motor archivos hay que indicar --desde.", file=sys.stderr)
        return 2

    errores = 0
    for f in filas:
        destino = SALIDA / f"{f['id']}.wav"
        lejos = "lejos" in f["efecto"].split(";")
        try:
            if a.motor == "inworld":
                audio = sintetizar_inworld(f["frase"], voces[f["quien"]], clave, modelo)
                with tempfile.NamedTemporaryFile(suffix=".wav") as tmp:
                    tmp.write(audio)
                    tmp.flush()
                    convertir(Path(tmp.name), destino, lejos)
            else:
                origen = next((a.desde / f"{f['id']}{ext}" for ext in (".wav", ".mp3")
                               if (a.desde / f"{f['id']}{ext}").exists()), None)
                if origen is None:
                    print(f"✗ {f['id']}: no está en {a.desde}")
                    errores += 1
                    continue
                convertir(origen, destino, lejos)
            print(f"✓ {f['id']}")
        except Exception as e:  # una frase mala no detiene el resto
            print(f"✗ {f['id']}: {e}")
            errores += 1
    return 1 if errores else 0


if __name__ == "__main__":
    raise SystemExit(main())
