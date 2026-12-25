import sys
import wave
from array import array
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "herramientas"))
import robot_llamadas as rl  # noqa: E402


def _wav(ruta, tramos, dur=60):
    d = array("h", [0] * (8000 * dur))
    for a, b in tramos:
        for i in range(int(a * 8000), int(b * 8000)):
            d[i] = 3000 if i % 2 else -3000
    with wave.open(str(ruta), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(d.tobytes())


def test_mide_respuesta_y_encima(tmp_path):
    base = tmp_path / "normal-1-1"
    _wav(f"{base}-dice.wav", [(2, 5), (15, 18)])
    _wav(f"{base}-oye.wav", [(1, 1.5), (7, 12), (16, 17), (20, 25)])
    m = rl.medir(base)
    assert m["primer_central"] == 1.0
    assert m["respuestas"] == [2.0, 2.0]
    assert m["encima_max"] == 1.0
    assert any("silencio" in f for f in m["fallas"]) is False


def test_dialplan_robot_existe():
    conf = (Path(__file__).resolve().parents[1] / "asterisk/extensions.conf").read_text(encoding="utf-8")
    for esc in ("normal", "hablador", "mudo", "cuelga", "interrumpe", "recado", "cita"):
        assert f"exten => {esc},1," in conf
    sonidos = Path(__file__).resolve().parents[1] / "sonidos/robot"
    import re
    for s in set(re.findall(r"aduana/robot/(\w+)(?!\$)", conf)) - {"j"}:
        assert (sonidos / f"{s}.wav").exists(), s
    for i in range(1, 36):   # respuestas del jefe que configura (robot-jefe)
        assert (sonidos / f"j{i:02d}.wav").exists(), i
