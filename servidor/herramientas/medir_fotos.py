"""Mide PaddleOCR contra la foto directo a Gemini para leer documentos de WhatsApp (Héctor 19-dic-2026).

Arma 15 fotos de ejemplo INVENTADAS (recibos, facturas, citaciones y recetas escritas a mano; nada de
pacientes reales), con lo que tiene una foto de celular: inclinada, algo borrosa, con ruido y en JPG.
Para cada forma mide el tiempo por foto y cuántos datos clave encontró (monto, fecha, medicamento...).

    python -m herramientas.medir_fotos --fuentes /ruta/a/fuentes        # solo PaddleOCR (sin clave)
    GOOGLE_API_KEY=... python -m herramientas.medir_fotos --gemini       # también Gemini

Las fuentes a mano (Caveat, Kalam, Homemade Apple; licencias OFL/Apache) se bajan de github.com/google/fonts.
En la VPS: limitar a 2 núcleos con `taskset -c 0,1` para medir como en producción.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import os
import random
import statistics
import time
import unicodedata
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

IMPRESA = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
IMPRESA_N = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
SERIF = "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"


@dataclass
class Muestra:
    nombre: str
    tipo: str
    lineas: list[tuple[str, str, int]]   # (texto, fuente, tamaño)
    claves: list[str]                     # lo que tiene que aparecer en lo leído
    campos: dict                          # lo que Gemini debería devolver


FUENTES = {"caveat.ttf": "ofl/caveat/Caveat%5Bwght%5D.ttf", "kalam.ttf": "ofl/kalam/Kalam-Regular.ttf",
           "homemade.ttf": "apache/homemadeapple/HomemadeApple-Regular.ttf"}


def bajar_fuentes(f: Path):
    import urllib.request
    f.mkdir(parents=True, exist_ok=True)
    for nombre, ruta in FUENTES.items():
        if not (f / nombre).exists():
            urllib.request.urlretrieve(f"https://raw.githubusercontent.com/google/fonts/main/{ruta}", f / nombre)


def muestras(f: Path) -> list[Muestra]:
    caveat, kalam, apple = str(f / "caveat.ttf"), str(f / "kalam.ttf"), str(f / "homemade.ttf")
    m = [
        Muestra("recibo-luz", "factura", [
            ("LUZ DEL SUR S.A.A.", IMPRESA_N, 44), ("RUC 20331898008", IMPRESA, 28), ("RECIBO DE ELECTRICIDAD", IMPRESA_N, 34),
            ("Suministro: 1234567", IMPRESA, 28), ("Cliente: JUAN PEREZ GOMEZ", IMPRESA, 28),
            ("Periodo: Noviembre 2026", IMPRESA, 28), ("Consumo: 212 kWh", IMPRESA, 28),
            ("Fecha de vencimiento: 28/12/2026", IMPRESA_N, 32), ("TOTAL A PAGAR S/ 145.30", IMPRESA_N, 40)],
            ["luz del sur", "28/12/2026", "145.30"], {"tipo": "factura", "monto": 145.30, "vence": "2026-12-28"}),
        Muestra("recibo-agua", "factura", [
            ("SEDAPAL", IMPRESA_N, 48), ("Recibo N° 0045-8812331", IMPRESA, 28), ("Titular: MARIA LOPEZ R.", IMPRESA, 28),
            ("Mes facturado: diciembre 2026", IMPRESA, 28), ("Vence: 05/01/2027", IMPRESA_N, 34),
            ("Importe total: S/ 68.90", IMPRESA_N, 38)],
            ["sedapal", "05/01/2027", "68.90"], {"tipo": "factura", "monto": 68.90, "vence": "2027-01-05"}),
        Muestra("internet", "factura", [
            ("MOVISTAR", IMPRESA_N, 48), ("Estado de cuenta - Internet Hogar", IMPRESA, 30),
            ("Código de pago: 987123456", IMPRESA, 28), ("Fecha de emisión: 15/12/2026", IMPRESA, 28),
            ("Último día de pago: 30/12/2026", IMPRESA_N, 32), ("Total: S/ 119.00", IMPRESA_N, 40)],
            ["movistar", "30/12/2026", "119.00"], {"tipo": "factura", "monto": 119.00, "vence": "2026-12-30"}),
        Muestra("factura-ferreteria", "factura", [
            ("FERRETERIA EL MARTILLO E.I.R.L.", IMPRESA_N, 34), ("FACTURA ELECTRONICA F001-00234", IMPRESA, 28),
            ("Av. Los Olivos 455 - SMP", IMPRESA, 26), ("2 Cemento Sol 42.5 kg    S/ 58.00", IMPRESA, 28),
            ("1 Fierro 1/2\"              S/ 39.50", IMPRESA, 28), ("Condición: crédito 15 días", IMPRESA, 28),
            ("Vencimiento: 03/01/2027", IMPRESA_N, 32), ("IMPORTE TOTAL S/ 97.50", IMPRESA_N, 36)],
            ["martillo", "03/01/2027", "97.50"], {"tipo": "factura", "monto": 97.50, "vence": "2027-01-03"}),
        Muestra("boleta-colegio", "factura", [
            ("I.E.P. SAN MARTIN DE PORRES", IMPRESA_N, 34), ("Pensión escolar - Enero 2027", IMPRESA, 30),
            ("Alumno: PEREZ LOPEZ, Carlos", IMPRESA, 28), ("Pagar hasta: 10/01/2027", IMPRESA_N, 34),
            ("Monto: S/ 450.00", IMPRESA_N, 40)],
            ["pension", "10/01/2027", "450.00"], {"tipo": "factura", "monto": 450.00, "vence": "2027-01-10"}),
        Muestra("citacion-juzgado", "citacion", [
            ("PODER JUDICIAL DEL PERÚ", SERIF, 38), ("Juzgado de Paz Letrado de Surco", SERIF, 32),
            ("CÉDULA DE NOTIFICACIÓN", SERIF, 34), ("Expediente: 01234-2026-0-1801-JP-CI-02", SERIF, 26),
            ("Se cita a: JUAN PEREZ GOMEZ", SERIF, 28), ("Audiencia única el día 22/12/2026", SERIF, 30),
            ("a las 10:30 horas", SERIF, 30), ("Lugar: Av. Benavides 1555, Santiago de Surco", SERIF, 28)],
            ["22/12/2026", "10:30", "benavides 1555"], {"tipo": "citacion", "fecha": "2026-12-22", "hora": "10:30"}),
        Muestra("citacion-fiscalia", "citacion", [
            ("MINISTERIO PÚBLICO", SERIF, 38), ("Fiscalía Provincial Penal de Lima", SERIF, 30),
            ("CITACIÓN", SERIF, 40), ("Señor(a): Rosa Díaz Campos", SERIF, 28),
            ("Concurrir el 07/01/2027 a las 09:00 horas", SERIF, 30), ("Jr. Carabaya 831, Cercado de Lima", SERIF, 28)],
            ["07/01/2027", "09:00", "carabaya 831"], {"tipo": "citacion", "fecha": "2027-01-07", "hora": "09:00"}),
        Muestra("cita-sunat", "citacion", [
            ("SUNAT", IMPRESA_N, 48), ("Esquela de citación", IMPRESA, 32), ("Contribuyente: PEREZ GOMEZ JUAN", IMPRESA, 28),
            ("Fecha: 29/12/2026  Hora: 15:00", IMPRESA_N, 32), ("Av. Garcilaso de la Vega 1472", IMPRESA, 28)],
            ["29/12/2026", "15:00", "garcilaso"], {"tipo": "citacion", "fecha": "2026-12-29", "hora": "15:00"}),
        Muestra("cita-colegio", "citacion", [
            ("Querido padre de familia:", kalam, 40), ("Lo esperamos en la reunión de", kalam, 40),
            ("entrega de libretas el", kalam, 40), ("viernes 23/12 a las 6 pm", kalam, 44),
            ("Aula 3B - Prof. Elena", kalam, 40)],
            ["23/12", "6 pm", "libretas"], {"tipo": "citacion", "fecha": "2026-12-23", "hora": "18:00"}),
        Muestra("receta-1", "receta", [
            ("Dra. Carmen Ramos - CMP 45821", IMPRESA_N, 30), ("Medicina Interna", IMPRESA, 26),
            ("Rp/", caveat, 60), ("Amoxicilina 500 mg", caveat, 60), ("1 tab c/8h x 7 días", caveat, 56),
            ("Paracetamol 500 mg", caveat, 60), ("1 tab c/8h si dolor", caveat, 56), ("Control: 05/01/2027", caveat, 56)],
            ["amoxicilina", "paracetamol", "05/01/2027"], {"tipo": "receta", "fecha": "2027-01-05"}),
        Muestra("receta-2", "receta", [
            ("Dr. Luis Vega - Pediatría", IMPRESA_N, 30), ("Ibuprofeno 100mg/5ml", kalam, 50),
            ("5 ml cada 8 horas por 3 días", kalam, 46), ("Loratadina jarabe", kalam, 50), ("5 ml c/24h x 5 días", kalam, 46)],
            ["ibuprofeno", "loratadina", "cada 8 horas"], {"tipo": "receta"}),
        Muestra("receta-3", "receta", [
            ("Clínica San Pablo", IMPRESA_N, 32), ("Omeprazol 20mg", apple, 44), ("1 en ayunas x 30 dias", apple, 40),
            ("Metformina 850", apple, 44), ("1 c/12h con comidas", apple, 40)],
            ["omeprazol", "metformina", "ayunas"], {"tipo": "receta"}),
        Muestra("receta-4", "receta", [
            ("Dr. P. Castillo  CMP 33201", caveat, 50), ("Losartán 50 mg", caveat, 58), ("1 diaria en la mañana", caveat, 54),
            ("Atorvastatina 20 mg", caveat, 58), ("1 en la noche", caveat, 54), ("Próx. control 15/01/2027", caveat, 54)],
            ["losartan", "atorvastatina", "15/01/2027"], {"tipo": "receta", "fecha": "2027-01-15"}),
        Muestra("nota-proveedor", "otro", [
            ("Sr. Pérez:", kalam, 44), ("Mañana llevo los 20 sacos", kalam, 44), ("de cemento a la obra.", kalam, 44),
            ("Saldo pendiente S/ 300", kalam, 44), ("Atte. Don Beto", kalam, 44)],
            ["cemento", "300", "beto"], {"tipo": "otro"}),
        Muestra("tarjeta-cumple", "otro", [
            ("¡Estás invitado!", IMPRESA_N, 44), ("Cumpleaños de Valentina", IMPRESA, 36),
            ("Sábado 27/12/2026 - 4:00 pm", IMPRESA_N, 34), ("Calle Las Flores 120, La Molina", IMPRESA, 30)],
            ["valentina", "27/12/2026", "flores 120"], {"tipo": "citacion", "fecha": "2026-12-27", "hora": "16:00"}),
    ]
    return m


def foto(m: Muestra, semilla: int, dificil: bool = False) -> bytes:
    """Dibuja el papel y lo deja como foto de celular enviada por WhatsApp."""
    rnd = random.Random(semilla)
    papel = Image.new("RGB", (1100, 140 + 95 * len(m.lineas)), (250, 248, 240))
    d = ImageDraw.Draw(papel)
    y = 60
    for texto, fuente, tam in m.lineas:
        d.text((60 + rnd.randint(-8, 8), y), texto, font=ImageFont.truetype(fuente, tam),
               fill=(rnd.randint(10, 40), rnd.randint(10, 40), rnd.randint(60, 120)) if "ttf" in fuente and
               "dejavu" not in fuente.lower() else (20, 20, 20))
        y += max(70, int(tam * 1.6))
    fondo = Image.new("RGB", (1280, max(1700, papel.height + 300)), (120, 110, 95))   # la mesa
    papel = papel.rotate(rnd.uniform(-12, 12) if dificil else rnd.uniform(-5, 5), expand=True, fillcolor=(120, 110, 95), resample=Image.BICUBIC)
    fondo.paste(papel, (rnd.randint(40, 120), rnd.randint(60, 160)))
    # luz despareja, algo de desenfoque y ruido
    sombra = Image.linear_gradient("L").resize(fondo.size).rotate(rnd.choice([0, 90, 180]))
    fondo = Image.composite(fondo, Image.eval(fondo, lambda v: int(v * 0.78)), sombra)
    fondo = fondo.filter(ImageFilter.GaussianBlur(rnd.uniform(1.8, 2.4) if dificil else rnd.uniform(0.6, 1.3)))
    ruido = Image.effect_noise(fondo.size, 14).convert("RGB")
    fondo = Image.blend(fondo, ruido, 0.12 if dificil else 0.06)
    fondo.thumbnail((900, 1200) if dificil else (1280, 1600))   # WhatsApp manda ~1280 px de lado
    b = io.BytesIO()
    fondo.save(b, "JPEG", quality=45 if dificil else 70)
    return b.getvalue()


def llano(t: str) -> str:
    t = unicodedata.normalize("NFD", (t or "").lower())
    return " ".join("".join(c for c in t if unicodedata.category(c) != "Mn").replace(",", ".").split())


def aciertos(texto: str, claves: list[str]) -> int:
    t = llano(texto).replace(" ", "")
    return sum(llano(c).replace(" ", "") in t for c in claves)


def medir_paddle(fotos, salida: Path | None):
    from secretaria import documentos
    t0 = time.perf_counter()
    documentos._ocr()
    carga = time.perf_counter() - t0
    tiempos, ok, total = [], 0, 0
    filas = []
    for m, img in fotos:
        t0 = time.perf_counter()
        texto = documentos.texto_de_imagen(img)
        dt = time.perf_counter() - t0
        a = aciertos(texto, m.claves)
        tiempos.append(dt)
        ok, total = ok + a, total + len(m.claves)
        filas.append((m.nombre, m.tipo, dt, a, len(m.claves)))
        if salida:
            (salida / f"{m.nombre}.ocr.txt").write_text(texto)
    return carga, tiempos, ok, total, filas


async def medir_gemini(fotos, modelo: str):
    from secretaria import documentos
    clave = os.environ["GOOGLE_API_KEY"]
    tiempos, filas, tipo_ok, campos_ok, campos_total = [], [], 0, 0, 0
    for m, img in fotos:
        t0 = time.perf_counter()
        doc = await documentos.leer_con_gemini(clave, img, "image/jpeg", modelo, date(2026, 12, 19))
        dt = time.perf_counter() - t0
        tiempos.append(dt)
        d = doc.__dict__ if doc else {}
        bien = sum(1 for k, v in m.campos.items() if k != "tipo" and str(d.get(k)) == str(v))
        n = len([k for k in m.campos if k != "tipo"])
        tipo_ok += d.get("tipo") == m.campos["tipo"]
        campos_ok, campos_total = campos_ok + bien, campos_total + n
        meds = ", ".join(x["nombre"] for x in d.get("medicamentos", []))
        filas.append((m.nombre, dt, d.get("tipo"), bien, n, meds))
    return tiempos, tipo_ok, campos_ok, campos_total, filas


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fuentes", default=str(Path(__file__).parent / "fuentes"))
    ap.add_argument("--guardar", default="", help="carpeta para dejar las fotos y lo leído (para revisar)")
    ap.add_argument("--gemini", action="store_true")
    ap.add_argument("--sin-paddle", action="store_true")
    ap.add_argument("--dificil", action="store_true", help="fotos malas: más borrosas, chuecas y comprimidas")
    ap.add_argument("--modelo", default=os.getenv("SECRETARIA_MODELO_TEXTO", "gemini-flash-lite-latest"))
    a = ap.parse_args()
    salida = Path(a.guardar) if a.guardar else None
    bajar_fuentes(Path(a.fuentes))
    fotos = [(m, foto(m, i, a.dificil)) for i, m in enumerate(muestras(Path(a.fuentes)))]
    if salida:
        salida.mkdir(parents=True, exist_ok=True)
        for m, img in fotos:
            (salida / f"{m.nombre}.jpg").write_bytes(img)
    print(f"{len(fotos)} fotos, {os.cpu_count()} núcleos visibles, "
          f"{statistics.mean(len(i) for _, i in fotos) / 1024:.0f} KB de promedio")
    if not a.sin_paddle:
        carga, t, ok, total, filas = medir_paddle(fotos, salida)
        print(f"\nPaddleOCR (PP-OCRv5 mobile): carga {carga:.1f} s; por foto {statistics.mean(t):.2f} s "
              f"(mín {min(t):.2f}, máx {max(t):.2f}); datos clave leídos {ok}/{total}")
        for nombre, tipo, dt, ac, n in filas:
            print(f"  {nombre:20} {tipo:9} {dt:5.2f} s  {ac}/{n}")
    if a.gemini:
        t, tipo_ok, c_ok, c_tot, filas = asyncio.run(medir_gemini(fotos, a.modelo))
        print(f"\nGemini ({a.modelo}): por foto {statistics.mean(t):.2f} s; tipo bien {tipo_ok}/{len(fotos)}; "
              f"campos exactos {c_ok}/{c_tot}")
        for nombre, dt, tipo, ok, n, meds in filas:
            print(f"  {nombre:20} {dt:5.2f} s  {tipo or '-':9} {ok}/{n}  {meds}")


if __name__ == "__main__":
    main()
