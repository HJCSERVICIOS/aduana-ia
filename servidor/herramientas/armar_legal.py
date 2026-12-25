"""Arma los Términos y la Política de Privacidad (HTML y PDF).

    python3 -m herramientas.armar_legal                    # servidor/legal (app y servidor)
    python3 -m herramientas.armar_legal --web CARPETA      # copia con el estilo de Radio Chacota

Los textos están en herramientas/legal/. Si cambia un texto, subir "version" en
datos.json y VERSION_REGLAS en app/planes.py: así se pide aceptar de nuevo.
Mientras falten datos del responsable, las páginas salen marcadas como borrador.
El PDF necesita Chromium (variable CHROMIUM o /opt/pw-browsers/chromium).
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
FUENTE = BASE / "herramientas" / "legal"
TITULOS = {"terminos": "Términos y Condiciones", "privacidad": "Política de Privacidad"}
OBLIGATORIOS = {"titular": "nombre o razón social", "ruc": "número de RUC",
                "domicilio": "domicilio", "correo": "correo de contacto"}
DESCARGA = """<script>
document.getElementById("pdf").download = "%s - Aduana IA.pdf";
</script>
"""


def datos() -> dict:
    return json.loads((FUENTE / "datos.json").read_text(encoding="utf-8"))


def _llenar(texto: str, valores: dict[str, str]) -> str:
    for k, v in valores.items():
        texto = texto.replace("{" + k + "}", v)
    return texto


def pagina(clave: str, web: bool = False, script: str = DESCARGA) -> str:
    d = datos()
    otra = "privacidad" if clave == "terminos" else "terminos"
    ext = ".html"
    valores = {k: html.escape(d[k]) if d[k] else f'<span class="falta">[falta: {nombre}]</span>'
               for k, nombre in OBLIGATORIOS.items()}
    cuerpo = _llenar((FUENTE / f"{clave}.html").read_text(encoding="utf-8"), valores | {"ext": ext}).strip()
    indice = "".join(f'<li><a href="#{i}">{t}</a></li>'
                     for i, t in re.findall(r'<section id="([^"]+)"><h2>(.+?)</h2>', cuerpo))
    completo = all(d[k] for k in OBLIGATORIOS)
    return _llenar((FUENTE / "plantilla.html").read_text(encoding="utf-8"), {
        "tema": "chacota" if web else "aduana", "marca": "Radio Chacota" if web else "Aduana IA",
        "titulo": TITULOS[clave], "clave": clave, "otra": otra, "otra_titulo": TITULOS[otra], "ext": ext,
        "fecha": d["fecha"], "indice": indice, "script": script.replace("%s", TITULOS[clave]),
        "volver": '<a href="index.html">← Volver a Radio Chacota</a>' if web else "",
        "borrador": "" if completo else '<div class="borrador"><div class="w">Borrador: faltan los datos '
                                        'del responsable y la revisión de un abogado.</div></div>\n',
        "cuerpo": cuerpo,
    })


def hacer_pdf(origen: Path, destino: Path):
    with tempfile.TemporaryDirectory() as perfil:
        subprocess.run([os.getenv("CHROMIUM", "/opt/pw-browsers/chromium"), "--headless", "--no-sandbox",
                        f"--user-data-dir={perfil}", "--no-pdf-header-footer",
                        f"--print-to-pdf={destino}", origen.resolve().as_uri()],
                       check=True, capture_output=True, timeout=120)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--web", type=Path, help="carpeta de la web de Radio Chacota")
    web = a.parse_args().web
    carpeta = web or BASE / "legal"
    carpeta.mkdir(parents=True, exist_ok=True)
    for clave in TITULOS:
        ruta = carpeta / f"{clave}.html"
        ruta.write_text(pagina(clave, web=bool(web)), encoding="utf-8")
        hacer_pdf(ruta, carpeta / f"{clave}.pdf")
        print("listo", ruta)


if __name__ == "__main__":
    main()
