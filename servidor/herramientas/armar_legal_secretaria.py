"""Arma los documentos legales de Secretaria VIP en servidor/public/ (Héctor 25-dic).

    python3 -m herramientas.armar_legal_secretaria                      # privacidad.html, terminos.html, contrato-encargo.pdf
    python3 -m herramientas.armar_legal_secretaria --abogado CARPETA    # los tres en PDF, para revisar o imprimir

Los textos están en herramientas/legal_secretaria/. Si cambia un texto: subir "version" en datos.json (es la que queda anotada
cuando un cliente acepta; ver secretaria/legal.py) y volver a correr esto.
Mientras falten datos de la empresa, salen marcados como borrador.
El PDF necesita Chromium (variable CHROMIUM o /opt/pw-browsers/chromium).
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
FUENTE = BASE / "herramientas" / "legal_secretaria"
SALIDA = BASE / "public"
HUELLA = FUENTE / "contrato.sha256"     # de qué texto salió el PDF: la prueba avisa si quedó viejo
TITULOS = {"privacidad": "Política de Privacidad", "terminos": "Términos y Condiciones",
           "contrato-encargo": "Contrato de Encargo de Tratamiento de Datos Personales"}
CONTRATO = "contrato-encargo"      # solo PDF (lo guarda el cliente); los otros dos, solo web
FALTA = {"titular": "nombre o razón social", "ruc": "RUC", "domicilio": "domicilio", "telefono": "teléfono",
         "whatsapp": "WhatsApp de soporte", "minutos_99": "minutos por definir",
         "correo_privacidad": "correo de privacidad", "correo_soporte": "correo de soporte"}


def datos() -> dict:
    return json.loads((FUENTE / "datos.json").read_text(encoding="utf-8"))


def _llenar(texto: str, valores: dict[str, str]) -> str:
    for k, v in valores.items():
        texto = texto.replace("{" + k + "}", v)
    return texto


def pagina(clave: str) -> str:
    d = datos()
    valores = {k: html.escape(d[k]) if d[k] else f'<span class="falta">[falta: {que}]</span>'
               for k, que in FALTA.items()}
    cuerpo = _llenar((FUENTE / f"{clave}.html").read_text(encoding="utf-8"), valores).strip()
    indice = "".join(f'<li><a href="#{i}">{t}</a></li>'
                     for i, t in re.findall(r'<section id="([^"]+)"[^>]*><h2>(.+?)</h2>', cuerpo))
    otros = " · ".join(f'<a href="{c}.{"pdf" if c == CONTRATO else "html"}">{t}</a>'
                       for c, t in TITULOS.items() if c != clave)
    borrador = "" if all(d[k] for k in FALTA) else (
        '<div class="borrador"><div class="w">Borrador: faltan datos de la empresa y la revisión de un '
        "abogado.</div></div>\n")
    return _llenar((FUENTE / "plantilla.html").read_text(encoding="utf-8"), {
        "titulo": TITULOS[clave], "fecha": d["fecha"], "indice": indice, "otros": otros,
        "borrador": borrador, "cuerpo": cuerpo})


def huella() -> str:
    return hashlib.sha256(pagina(CONTRATO).encode()).hexdigest()


def hacer_pdf(clave: str, destino: Path):
    with tempfile.TemporaryDirectory() as tmp:
        origen = Path(tmp) / f"{clave}.html"
        origen.write_text(pagina(clave), encoding="utf-8")
        subprocess.run([os.getenv("CHROMIUM", "/opt/pw-browsers/chromium"), "--headless", "--no-sandbox",
                        f"--user-data-dir={tmp}/perfil", "--no-pdf-header-footer", f"--print-to-pdf={destino}",
                        origen.as_uri()], check=True, capture_output=True, timeout=120)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--abogado", type=Path, help="carpeta donde dejar los tres documentos en PDF")
    carpeta = a.parse_args().abogado
    if carpeta:
        carpeta.mkdir(parents=True, exist_ok=True)
        for clave, titulo in TITULOS.items():
            hacer_pdf(clave, carpeta.resolve() / f"{titulo} - Secretaria VIP.pdf")
        return
    SALIDA.mkdir(exist_ok=True)
    for clave in TITULOS:
        if clave == CONTRATO:
            hacer_pdf(clave, SALIDA / f"{clave}.pdf")
        else:
            (SALIDA / f"{clave}.html").write_text(pagina(clave), encoding="utf-8")
    HUELLA.write_text(huella() + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
