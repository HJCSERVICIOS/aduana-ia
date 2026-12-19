"""Aviso al instante, por WhatsApp, en texto y en VOZ (Héctor 15-dic).

Para el profesional que está en ruta o fuera de Lima: cada mensaje le llega apenas cuelga
quien llamó, como nota de voz de su secretaria. WhatsApp lo entrega cuando vuelve la señal.

  "Ingeniero, lo llamó Juan Pérez, de la empresa Repuestos Andinos, a las 10:15. Me indica que
   sus repuestos para la maquinaria pesada ya están en Lima. Comuníquese con él para que se los
   envíe. Su número es 987 654 321."

La voz se genera en el propio servidor con Piper (gratis, ya aprobado para el portero). Si Piper
no está instalado, se manda solo el texto. n8n sube el audio a WhatsApp como nota de voz.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import uuid
from datetime import datetime

from loguru import logger

from .modelos import Ficha
from .profesiones import perfil

VOZ_PIPER = os.getenv("SECRETARIA_VOZ_PIPER", "/srv/voces/es_MX-claude-high.onnx")
CARPETA_AVISOS = os.getenv("SECRETARIA_AVISOS_DIR", "/srv/avisos")


def numero_hablado(numero: str) -> str:
    """'987654321' → '987 654 321' (se entiende mejor en voz)."""
    n = "".join(c for c in numero or "" if c.isdigit())
    return " ".join(n[i:i + 3] for i in range(0, len(n), 3))


def vocativo(ficha: Ficha, inicio: bool = True) -> str:
    """Cómo le habla la secretaria a su jefe: 'Doctor', 'Señorita', 'María' (en minúscula a media frase)."""
    if ficha.tratamiento == "nombre":
        return (ficha.nombre.split() or [""])[0]
    trato = ficha.tratamiento or perfil(ficha.rubro).titulo(ficha.genero)
    return trato[:1].upper() + trato[1:] if inicio else trato.lower()


def guion(ficha: Ficha, mensaje: dict, hora: datetime) -> str:
    """Lo que dice la nota de voz (y el texto del WhatsApp)."""
    trato = vocativo(ficha)
    quien = mensaje.get("nombre") or "una persona que no dio su nombre"
    empresa = f", de la empresa {mensaje['empresa']}" if mensaje.get("empresa") else ""
    partes = [f"{trato[:1].upper() + trato[1:]}, lo llamó {quien}{empresa}, a las {hora.strftime('%H:%M')}."
              if ficha.genero != "f" else
              f"{trato[:1].upper() + trato[1:]}, la llamó {quien}{empresa}, a las {hora.strftime('%H:%M')}."]
    if mensaje.get("urgente"):
        partes.insert(0, "Es urgente.")
    partes.append(f"Me indica lo siguiente: {mensaje.get('resumen') or mensaje.get('mensaje', '')}".rstrip(". ") + ".")
    if mensaje.get("celular"):
        partes.append(f"Su número es {numero_hablado(mensaje['celular'])}.")
    return " ".join(partes)


async def sintetizar(texto: str, voz: str = "") -> str:
    """Genera la nota de voz (OGG/Opus, el formato de WhatsApp). Devuelve la ruta o '' si no se pudo."""
    voz = voz if voz and os.path.exists(voz) else VOZ_PIPER    # voz de hombre si eligió «secretario»
    if not (shutil.which("piper") and shutil.which("ffmpeg") and os.path.exists(voz)):
        return ""
    os.makedirs(CARPETA_AVISOS, exist_ok=True)
    base = os.path.join(CARPETA_AVISOS, uuid.uuid4().hex[:12])
    try:
        p = await asyncio.create_subprocess_exec("piper", "--model", voz, "--output_file", base + ".wav",
                                                 stdin=asyncio.subprocess.PIPE)
        # «Activo la función…»: la tilde solo para la voz, para que suene ac-TÍ-vo (lo escrito va sin tilde)
        para_voz = re.sub(r"\b([Aa])ctivo\b", r"\1ctívo", texto)
        await asyncio.wait_for(p.communicate(para_voz.encode()), timeout=30)
        f = await asyncio.create_subprocess_exec("ffmpeg", "-y", "-loglevel", "error", "-i", base + ".wav",
                                                 "-c:a", "libopus", "-b:a", "24k", base + ".ogg")
        await asyncio.wait_for(f.wait(), timeout=30)
        os.remove(base + ".wav")
        return base + ".ogg" if os.path.exists(base + ".ogg") else ""
    except Exception as e:
        logger.warning(f"Secretaria: no se pudo generar la nota de voz: {e}")
        return ""
