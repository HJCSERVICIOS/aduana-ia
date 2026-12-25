"""Genera las notas de voz (edge-tts, voz de hombre peruano) y las fotos de documentos (PIL) de las pruebas.
Se corre en la PC/nube, no en la VPS:  python generar.py   (necesita edge-tts, Pillow y ffmpeg)."""
import asyncio
import random
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from casos import DOCUMENTOS, ORDENES

AQUI = Path(__file__).parent
VOCES = ["es-PE-AlexNeural", "es-PE-CamilaNeural"]


async def audios():
    import edge_tts
    (AQUI / "audios").mkdir(exist_ok=True)
    for i, (cid, frase, _) in enumerate(ORDENES):
        destino = AQUI / "audios" / f"{cid}.ogg"
        if destino.exists():
            continue
        mp3 = destino.with_suffix(".mp3")
        await edge_tts.Communicate(frase, VOCES[i % 2], rate="+5%").save(str(mp3))
        # como WhatsApp: Opus mono 16 kHz, con un poco de ruido de calle
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-i", str(mp3), "-f", "lavfi", "-i",
                        "anoisesrc=color=pink:amplitude=0.015", "-filter_complex", "amix=inputs=2:duration=first",
                        "-ac", "1", "-ar", "16000", "-c:a", "libopus", "-b:a", "16k", str(destino)], check=True)
        mp3.unlink()


def foto(lineas: list[str], destino: Path, semilla: int):
    r = random.Random(semilla)
    fuente = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    negrita = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    w, h = 900, 120 + 70 * len(lineas)
    papel = Image.new("RGB", (w, h), (250, 249, 244))
    d = ImageDraw.Draw(papel)
    y = 50
    for i, t in enumerate(lineas):
        f = ImageFont.truetype(negrita if i == 0 else fuente, 34 if i == 0 else 27)
        d.text((50, y), t, fill=(20, 20, 30), font=f)
        y += 70
    d.rectangle([20, 20, w - 20, h - 20], outline=(120, 120, 120), width=2)
    # como foto de celular: sobre una mesa, algo torcida, sombra y desenfoque leve
    mesa = Image.new("RGB", (w + 160, h + 160), (95 + r.randint(0, 30), 70, 50))
    papel = papel.rotate(r.uniform(-4, 4), expand=True, fillcolor=(95, 70, 50))
    mesa.paste(papel, (80 - (papel.width - w) // 2, 80 - (papel.height - h) // 2))
    mesa = mesa.filter(ImageFilter.GaussianBlur(0.8))
    mesa.save(destino, "JPEG", quality=70)


def fotos():
    (AQUI / "fotos").mkdir(exist_ok=True)
    for i, (cid, _tipo, lineas, _) in enumerate(DOCUMENTOS):
        foto(lineas, AQUI / "fotos" / f"{cid}.jpg", i)


if __name__ == "__main__":
    fotos()
    asyncio.run(audios())
