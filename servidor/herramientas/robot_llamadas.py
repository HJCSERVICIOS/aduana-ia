#!/usr/bin/env python3
"""Robot de pruebas: llama a la central muchas veces con voces grabadas y mide cómo responde.

Corre en la VPS, en /srv/aduana-ia/servidor (usa `docker compose exec asterisk`):

    python3 herramientas/robot_llamadas.py --abuelitos 160 --secretaria 40
    python3 herramientas/robot_llamadas.py --solo-analizar 1734650000   # vuelve a analizar desde esa hora

Cada llamada entra por [robot-central] (como una llamada de verdad) y el lado [robot] hace de
persona: habla con las voces de sonidos/robot y graba aparte lo que OYE (la central) y lo que DICE.
Con eso se mide, sin oídos humanos:
- cuánto tarda la central en hablar después de que el robot se calla (abuelitos: ~2 s; secretaria: rápido),
- si la central le habla ENCIMA al robot (debe callarse apenas habla),
- silencios largos (nadie habla),
- cuánto dura la llamada (abuelitos: máx. 59 s desde que contestan).
El informe queda en buzon/robot/informe-<hora>.md.
"""

from __future__ import annotations

import argparse
import math
import random
import statistics
import subprocess
import sys
import threading
import time
import wave
from array import array
from pathlib import Path

CARPETA = Path("buzon/robot")
TRAMO = 160          # 20 ms a 8 kHz
UMBRAL = 300         # RMS: silencio ~10, voz 2.000-8.000
GRACIA_S = 0.6       # lo que puede tardar la central en callarse cuando el robot empieza a hablar
ESCENAS_ABUELOS = ["normal"] * 7 + ["hablador"] * 4 + ["mudo"] * 3 + ["cuelga"] * 3 + ["interrumpe"] * 3
ESCENAS_SECRETARIA = ["recado", "cita"]


# ---------------------------------------------------------------- llamar
def asterisk(cmd: str) -> str:
    r = subprocess.run(["docker", "compose", "exec", "-T", "asterisk", "asterisk", "-rx", cmd],
                       capture_output=True, text=True, timeout=30)
    return r.stdout


def en_curso(endpoint: str) -> int:
    return sum(1 for l in asterisk("core show channels concise").splitlines() if l.startswith(f"PJSIP/{endpoint}-"))


def lanzar(numero: str, escena: str):
    asterisk(f"channel originate Local/{numero}@robot-central/n extension {escena}@robot")


def tanda(numero: str, escenas: list[str], total: int, endpoint: str, ranuras: int, cada: float, log: list):
    for i in range(total):
        while en_curso(endpoint) >= ranuras:
            time.sleep(2)
        esc = escenas[i % len(escenas)]
        antes = en_curso(endpoint)
        lanzar(numero, esc)
        for _ in range(12):        # espera a que la central la tome (timbra 3-5 s) antes de contar ranuras
            time.sleep(1.5)
            if en_curso(endpoint) > antes:
                break
        log.append((time.time(), numero, esc))
        print(f"  {time.strftime('%H:%M:%S')} {numero} #{i + 1}/{total} {esc}", flush=True)
        time.sleep(cada)


# ---------------------------------------------------------------- medir
def niveles(ruta: Path) -> list[bool]:
    with wave.open(str(ruta)) as w:
        datos = array("h", w.readframes(w.getnframes()))
    voz = []
    for i in range(0, len(datos) - TRAMO + 1, TRAMO):
        t = datos[i:i + TRAMO]
        voz.append(math.sqrt(sum(x * x for x in t) / TRAMO) > UMBRAL)
    return voz


def tramos(voz: list[bool], unir_s: float = 0.5) -> list[tuple[float, float]]:
    """Intervalos (inicio, fin) en segundos donde hay voz, uniendo pausas cortas."""
    out: list[list[float]] = []
    for i, v in enumerate(voz):
        if not v:
            continue
        t = i * 0.02
        if out and t - out[-1][1] <= unir_s:
            out[-1][1] = t + 0.02
        else:
            out.append([t, t + 0.02])
    return [(a, b) for a, b in out if b - a >= 0.1]


def medir(base: Path) -> dict | None:
    oye, dice = Path(f"{base}-oye.wav"), Path(f"{base}-dice.wav")
    if not oye.exists() or not dice.exists():
        return None
    try:
        central, robot = niveles(oye), niveles(dice)
    except (wave.Error, EOFError):      # todavía se está grabando
        return None
    n = max(len(central), len(robot))
    central += [False] * (n - len(central))
    robot += [False] * (n - len(robot))
    dur = n * 0.02
    habla_c, habla_r = tramos(central), tramos(robot)
    escena = base.name.split("-")[0]
    m = {"llamada": base.name, "escena": escena, "dur": round(dur, 1),
         "primer_central": round(habla_c[0][0], 1) if habla_c else None}
    # Encima: la central sigue hablando mientras habla el robot (pasada la gracia)
    encima = []
    for a, b in habla_r:
        frames = [i for i in range(int((a + GRACIA_S) / 0.02), int(b / 0.02)) if i < n and central[i]]
        encima.append(len(frames) * 0.02)
    m["encima_max"] = round(max(encima, default=0), 1)
    m["encima_total"] = round(sum(encima), 1)
    # Respuesta: desde que el robot se calla hasta que la central habla (si habla antes que el robot otra vez)
    resp, sin_resp = [], 0
    fin_util = dur - 8          # la risa final no se cuenta
    for k, (a, b) in enumerate(habla_r):
        siguiente_r = habla_r[k + 1][0] if k + 1 < len(habla_r) else dur
        prox = next((c for c, _ in habla_c if c >= b - 0.05), None)
        if prox is not None and prox < siguiente_r:
            if prox < fin_util or escena not in ESCENAS_ABUELOS:
                resp.append(prox - b)
        elif siguiente_r - b >= 4:
            sin_resp += 1
    m["respuestas"] = [round(x, 1) for x in resp]
    m["resp_media"] = round(statistics.mean(resp), 1) if resp else None
    m["resp_min"] = round(min(resp), 1) if resp else None
    m["resp_max"] = round(max(resp), 1) if resp else None
    m["sin_respuesta"] = sin_resp
    # Silencio más largo (nadie habla) entre la primera y la última voz de la central
    if habla_c:
        todo = sorted(habla_c + habla_r)
        hueco, fin = 0.0, todo[0][1]
        for a, b in todo[1:]:
            hueco = max(hueco, a - fin)
            fin = max(fin, b)
        m["silencio_max"] = round(hueco, 1)
    else:
        m["silencio_max"] = round(dur, 1)
    m["fallas"] = fallas(m)
    return m


def fallas(m: dict) -> list[str]:
    f = []
    esc = m["escena"]
    if m["primer_central"] is None:
        return ["la central nunca habló"]
    if esc in ESCENAS_ABUELOS:
        if m["primer_central"] > 3:
            f.append(f"el «aló» tardó {m['primer_central']} s")
        if esc != "cuelga" and m["dur"] > 61.5:
            f.append(f"duró {m['dur']} s (más de 59)")
        if esc != "cuelga" and m["dur"] < 45:
            f.append(f"se cortó a los {m['dur']} s")
        if m["encima_max"] > 1.0:
            f.append(f"le habló encima {m['encima_max']} s")
        if m["resp_min"] is not None and m["resp_min"] < 1.4:
            f.append(f"se metió a los {m['resp_min']} s de callarse")
        if m["resp_max"] is not None and m["resp_max"] > 4.5:
            f.append(f"tardó {m['resp_max']} s en responder")
        if m["silencio_max"] > 8.5:
            f.append(f"silencio de {m['silencio_max']} s")
    else:
        if m["primer_central"] > 9:
            f.append(f"tardó {m['primer_central']} s en contestar")
        if m["encima_max"] > 1.5:
            f.append(f"le habló encima {m['encima_max']} s")
        if m["resp_max"] is not None and m["resp_max"] > 4.0:
            f.append(f"tardó {m['resp_max']} s en responder")
        if m["sin_respuesta"]:
            f.append(f"{m['sin_respuesta']} veces no respondió")
        if m["dur"] < 20:
            f.append(f"se cortó a los {m['dur']} s")
        if m["silencio_max"] > 9:
            f.append(f"silencio de {m['silencio_max']} s")
    return f


def informe(desde: float, log_bot: str = "") -> str:
    bases = sorted({p.with_name(p.name[:-8]) for p in CARPETA.glob("*-oye.wav") if p.stat().st_mtime >= desde})
    filas = [m for b in bases if (m := medir(b))]
    lineas = [f"# Robot de llamadas — {time.strftime('%d-%m-%Y %H:%M')}", "",
              f"Llamadas medidas: {len(filas)}", ""]
    lineas.append("| Escena | Llamadas | Sin fallas | Aló (s) | Responde tras callarse (s, prom / mín / máx) | Encima máx (s) | Duración prom (s) |")
    lineas.append("|---|---|---|---|---|---|---|")
    for esc in sorted({m["escena"] for m in filas}):
        g = [m for m in filas if m["escena"] == esc]
        ok = sum(1 for m in g if not m["fallas"])
        alo = [m["primer_central"] for m in g if m["primer_central"] is not None]
        r = [x for m in g for x in m["respuestas"]]
        lineas.append(f"| {esc} | {len(g)} | {ok} | " + (f"{statistics.mean(alo):.1f}" if alo else "—") + " | "
                      + (f"{statistics.mean(r):.1f} / {min(r):.1f} / {max(r):.1f}" if r else "—")
                      + f" | {max(m['encima_max'] for m in g):.1f} | {statistics.mean(m['dur'] for m in g):.1f} |")
    malas = [m for m in filas if m["fallas"]]
    detalle = ["", "## Detalle por llamada", "", "| Llamada | Dura | Aló | Respuestas (s) | Encima | Silencio máx |", "|---|---|---|---|---|---|"]
    for m in filas:
        detalle.append(f"| {m['llamada']} | {m['dur']} | {m['primer_central']} | {' '.join(map(str, m['respuestas']))} | "
                       f"{m['encima_max']} | {m['silencio_max']} |")
    lineas += ["", f"## Llamadas con fallas ({len(malas)})", ""]
    for m in malas:
        lineas.append(f"- {m['llamada']}: " + "; ".join(m["fallas"]))
    lineas += detalle
    if log_bot:
        lineas += ["", "## Errores en el registro del bot", "", "```", log_bot[-3000:], "```"]
    return "\n".join(lineas)


def errores_bot(desde: float) -> str:
    r = subprocess.run(["docker", "compose", "logs", "--since", f"{int(time.time() - desde) + 5}s", "bot"],
                       capture_output=True, text=True)
    return "\n".join(l for l in r.stdout.splitlines() if "ERROR" in l or "Traceback" in l)[-3000:]


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--abuelitos", type=int, default=0)
    ap.add_argument("--secretaria", type=int, default=0)
    ap.add_argument("--ranuras-abuelos", type=int, default=1)
    ap.add_argument("--cada", type=float, default=4.0, help="segundos entre llamadas de una misma tanda")
    ap.add_argument("--solo-analizar", type=float, default=0)
    a = ap.parse_args(argv)
    CARPETA.mkdir(parents=True, exist_ok=True)
    if a.solo_analizar:
        print(informe(a.solo_analizar))
        return 0
    inicio = time.time()
    log: list = []
    esc_a = ESCENAS_ABUELOS[:]
    random.shuffle(esc_a)
    hilos = [threading.Thread(target=tanda, args=("600", esc_a, a.abuelitos, "abuelos", a.ranuras_abuelos, a.cada, log)),
             threading.Thread(target=tanda, args=("602", ESCENAS_SECRETARIA, a.secretaria, "secretaria", 1, a.cada, log))]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    print("Esperando que terminen las últimas llamadas...", flush=True)
    time.sleep(10)
    while en_curso("abuelos") or en_curso("secretaria"):
        time.sleep(3)
    time.sleep(5)
    texto = informe(inicio, errores_bot(inicio))
    salida = CARPETA / f"informe-{time.strftime('%Y%m%d-%H%M')}.md"
    salida.write_text(texto, encoding="utf-8")
    print(texto)
    print(f"\nInforme: {salida}  (analizar de nuevo: --solo-analizar {int(inicio)})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
