"""Pito sobre datos personales en los audios que irán a Radio Chacota.

Recibe las palabras con tiempos que da faster-whisper y decide qué tramos
tapar: números largos (DNI, cuentas, teléfonos), números dictados, nombres
de quien llama y nombres de empresas. Después arma el comando de FFmpeg que
silencia esos tramos y pone un pito encima.

Es conservador a propósito: es mejor pitar de más que publicar un dato.
Igual todo pasa por revisión humana antes de publicarse.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

MARGEN_S = 0.15  # se tapa un poquito antes y después de cada palabra


@dataclass
class Palabra:
    texto: str
    inicio: float
    fin: float


@dataclass
class Tramo:
    inicio: float
    fin: float
    motivo: str


def _limpia(t: str) -> str:
    t = unicodedata.normalize("NFD", t.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"[^\w@.]", "", t)


DIGITOS_DICHOS = {
    "cero", "uno", "una", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve",
    "diez", "once", "doce", "trece", "catorce", "quince", "veinte", "treinta", "cuarenta",
    "cincuenta", "sesenta", "setenta", "ochenta", "noventa", "cien", "ciento", "mil",
}
# Después de estas frases viene un nombre propio.
ANTES_DE_NOMBRE = [
    ("me", "llamo"), ("mi", "nombre", "es"), ("le", "habla"), ("te", "habla"), ("le", "saluda"),
    ("te", "saluda"), ("soy",), ("habla",), ("de", "parte", "de"), ("con", "el", "senor"),
    ("con", "la", "senora"), ("con", "la", "senorita"),
]
EMPRESAS = {
    "bcp", "interbank", "bbva", "scotiabank", "banbif", "pichincha", "falabella", "ripley",
    "oechsle", "claro", "movistar", "entel", "bitel", "mibanco", "caja", "financiera", "efectiva",
    "credicorp", "pacifico", "rimac", "mapfre", "laive", "sedapal", "luz", "enel", "plaza",
}
ANTES_DE_EMPRESA = [("del", "banco"), ("de", "la", "empresa"), ("llamo", "de"), ("llamamos", "de"),
                    ("estudio",), ("de", "la", "financiera"), ("de", "la", "caja")]
COMUNES = {"aló", "alo", "buenas", "buenos", "señor", "señora", "senor", "senora", "sí", "si", "no",
           "ya", "bueno", "hola", "gracias", "usted", "el", "la", "de", "del", "que"}


def tramos_sensibles(palabras: list[Palabra]) -> list[Tramo]:
    limpias = [_limpia(p.texto) for p in palabras]
    marcar: dict[int, str] = {}

    for i, (p, l) in enumerate(zip(palabras, limpias)):
        digitos = re.sub(r"\D", "", p.texto)
        if len(digitos) >= 3:
            marcar[i] = "número"
        elif "@" in p.texto:
            marcar[i] = "correo"
        elif l in EMPRESAS:
            marcar[i] = "empresa"

    # Números dictados: 3 o más palabras-número seguidas.
    i = 0
    while i < len(limpias):
        j = i
        while j < len(limpias) and (limpias[j] in DIGITOS_DICHOS or limpias[j].isdigit()):
            j += 1
        if j - i >= 3:
            for k in range(i, j):
                marcar[k] = "número dictado"
        i = max(j, i + 1)

    # Nombres y empresas después de frases típicas: hasta 3 palabras siguientes.
    for frases, motivo in ((ANTES_DE_NOMBRE, "nombre"), (ANTES_DE_EMPRESA, "empresa")):
        for i in range(len(limpias)):
            for f in frases:
                if tuple(limpias[i:i + len(f)]) == f:
                    k = i + len(f)
                    tomadas = 0
                    while k < len(palabras) and tomadas < 3:
                        if limpias[k] in COMUNES:
                            break
                        marcar[k] = motivo
                        tomadas += 1
                        if palabras[k].texto.rstrip().endswith((".", ",", "?", "!")):
                            break
                        k += 1

    # Nombres propios sueltos: palabra con mayúscula que no empieza frase.
    for i in range(1, len(palabras)):
        t = palabras[i].texto.strip()
        previa = palabras[i - 1].texto.rstrip()
        if (t[:1].isupper() and not previa.endswith((".", "?", "!", "¿", "¡"))
                and limpias[i] not in COMUNES and i not in marcar):
            marcar[i] = "nombre propio"

    tramos: list[Tramo] = []
    for i in sorted(marcar):
        ini = max(0.0, palabras[i].inicio - MARGEN_S)
        fin = palabras[i].fin + MARGEN_S
        if tramos and ini <= tramos[-1].fin:
            tramos[-1].fin = max(tramos[-1].fin, fin)
        else:
            tramos.append(Tramo(ini, fin, marcar[i]))
    return tramos


def comando_ffmpeg(entrada: str, salida: str, tramos: list[Tramo], frecuencia: int = 1000) -> list[str]:
    """Silencia los tramos y pone un pito encima. Sin tramos, solo convierte."""
    if not tramos:
        return ["ffmpeg", "-y", "-loglevel", "error", "-i", entrada, "-ac", "1", salida]
    dentro = "+".join(f"between(t,{t.inicio:.2f},{t.fin:.2f})" for t in tramos)
    filtro = (
        f"[0:a]volume=0:enable='{dentro}'[voz];"
        f"[1:a]volume=0.25,volume=0:enable='not({dentro})'[pito];"
        f"[voz][pito]amix=inputs=2:duration=first:normalize=0[sal]"
    )
    return ["ffmpeg", "-y", "-loglevel", "error", "-i", entrada,
            "-f", "lavfi", "-i", f"sine=frequency={frecuencia}:sample_rate=16000",
            "-filter_complex", filtro, "-map", "[sal]", "-ac", "1", salida]
