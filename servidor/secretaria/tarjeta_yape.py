"""La tarjeta de cobro por Yape de cada doctor (Héctor 15-dic, 8:46).

Igual que la del pollo, pero de la Secretaria VIP: arriba el NOMBRE del doctor, "Tu Secretaria VIP
requiere el pago de tu suscripción", "Yapea al <número>", el QR del Yape de la empresa (siempre el
mismo) y el MONTO de SU plan. Se arma en el momento, una por doctor, y n8n la manda por WhatsApp.

El QR se dibuja nítido desde su texto (SECRETARIA_YAPE_QR_TEXTO, el contenido del QR de la empresa)
o, si no está, se pega la imagen SECRETARIA_YAPE_QR. Ninguno de los dos va al repositorio.
"""

from __future__ import annotations

import io
import os

from PIL import Image, ImageDraw, ImageFont

MORADO = (116, 34, 132)
MORADO_OSCURO = (74, 20, 90)
TURQUESA = (0, 205, 190)
BLANCO = (255, 255, 255)
ANCHO, ALTO = 800, 1300
FUENTES = ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
           "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf")
FUENTES_NORMAL = ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                  "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf")


def _fuente(tam: int, negrita: bool = True):
    for ruta in (FUENTES if negrita else FUENTES_NORMAL):
        if os.path.exists(ruta):
            return ImageFont.truetype(ruta, tam)
    return ImageFont.load_default(tam)


def _centrado(d: ImageDraw.ImageDraw, y: int, texto: str, fuente, color, ancho_max: int = ANCHO - 60) -> int:
    """Escribe centrado; si no cabe, achica la letra. Devuelve la y siguiente."""
    while d.textlength(texto, font=fuente) > ancho_max and fuente.size > 18:
        fuente = fuente.font_variant(size=fuente.size - 2)
    w = d.textlength(texto, font=fuente)
    d.text(((ANCHO - w) / 2, y), texto, font=fuente, fill=color)
    alto = fuente.getbbox(texto)[3]
    return y + alto


def mayuscula(trato_nombre: str) -> str:
    """'doctor Carlos Concha' → 'Doctor Carlos Concha' (Héctor 15:46: el trato va con mayúscula)."""
    return trato_nombre[:1].upper() + trato_nombre[1:]


def _saludo(d: ImageDraw.ImageDraw, y: int, trato_nombre: str) -> int:
    """'¡Hola, ingeniero Juan Guevara!' en una línea; si es largo, '¡Hola,' arriba y el trato+nombre abajo."""
    trato_nombre = mayuscula(trato_nombre)
    texto = f"¡Hola, {trato_nombre}!"
    if d.textlength(texto, font=_fuente(52)) <= ANCHO - 60:
        return _centrado(d, y, texto, _fuente(52), BLANCO)
    y = _centrado(d, y, "¡Hola,", _fuente(46), BLANCO) + 10
    return _centrado(d, y, f"{trato_nombre}!", _fuente(48), BLANCO)


def imagen_qr(texto_qr: str = "", ruta_imagen: str = "", lado: int = 440) -> Image.Image:
    if texto_qr:
        import qrcode
        q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=1)
        q.add_data(texto_qr)
        q.make(fit=True)
        img = q.make_image(fill_color=MORADO_OSCURO, back_color="white").convert("RGB")
    elif ruta_imagen and os.path.exists(ruta_imagen):
        img = Image.open(ruta_imagen).convert("RGB")
    else:
        raise FileNotFoundError("Falta el QR del Yape (SECRETARIA_YAPE_QR_TEXTO o SECRETARIA_YAPE_QR)")
    return img.resize((lado, lado), Image.NEAREST)


def tarjeta(nombre_doctor: str, monto: float, numero_yape: str, *, detalle: str = "", texto_qr: str = "",
            ruta_imagen: str = "", motivo: tuple[str, str] = ("Tu Secretaria VIP requiere", "el pago de su sueldo")
            ) -> bytes:
    """PNG listo para WhatsApp."""
    im = Image.new("RGB", (ANCHO, ALTO + 44 * detalle.count("\n")), MORADO)
    d = ImageDraw.Draw(im)
    y = _saludo(d, 50, nombre_doctor) + 34
    y = _centrado(d, y, motivo[0], _fuente(40), BLANCO) + 10
    y = _centrado(d, y, motivo[1], _fuente(40), BLANCO) + 40
    y = _centrado(d, y, "Yapea al", _fuente(34), TURQUESA) + 12
    numero = " ".join(numero_yape[i:i + 3] for i in range(0, len(numero_yape), 3)) if numero_yape.isdigit() \
        else numero_yape
    y = _centrado(d, y, numero, _fuente(78), BLANCO) + 36
    # QR en recuadro blanco redondeado
    qr = imagen_qr(texto_qr, ruta_imagen)
    caja = 500
    x0 = (ANCHO - caja) // 2
    d.rounded_rectangle((x0, y, x0 + caja, y + caja), radius=36, fill=BLANCO)
    im.paste(qr, (x0 + (caja - qr.width) // 2, y + (caja - qr.height) // 2))
    y += caja + 36
    y = _centrado(d, y, "MONTO A PAGAR", _fuente(32), TURQUESA) + 16
    monto_txt = f"S/ {monto:,.2f}"
    f = _fuente(76)
    w = d.textlength(monto_txt, font=f)
    d.rounded_rectangle(((ANCHO - w) / 2 - 40, y, (ANCHO + w) / 2 + 40, y + 108), radius=20, fill=BLANCO)
    d.text(((ANCHO - w) / 2, y + 10), monto_txt, font=f, fill=MORADO_OSCURO)
    y += 108 + 18
    y = _centrado(d, y, "Exacto, con céntimos", _fuente(26, False), BLANCO) + 14
    for linea in detalle.split("\n") if detalle else []:
        y = _centrado(d, y, linea, _fuente(24, False), BLANCO) + 8
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


VERDE = (46, 204, 113)


def tarjeta_confirmacion(nombre_doctor: str, monto: float, *, titulo: str = "¡Pago confirmado!",
                         lineas: list[str] | None = None, pie: str = "Gracias por confiar en tu Secretaria VIP") -> bytes:
    """PNG de 'pago recibido' (Héctor 8:52): mismo estilo que la de cobro, con check verde."""
    alto = 1000
    im = Image.new("RGB", (ANCHO, alto), MORADO)
    d = ImageDraw.Draw(im)
    y = _saludo(d, 50, nombre_doctor) + 40
    # check verde en círculo blanco
    cx, r = ANCHO // 2, 95
    d.ellipse((cx - r, y, cx + r, y + 2 * r), fill=BLANCO)
    d.line([(cx - 48, y + r + 2), (cx - 12, y + r + 40), (cx + 52, y + r - 38)], fill=VERDE, width=24, joint="curve")
    y += 2 * r + 36
    y = _centrado(d, y, titulo, _fuente(56), BLANCO) + 30
    monto_txt = f"S/ {monto:,.2f}"
    f = _fuente(64)
    w = d.textlength(monto_txt, font=f)
    d.rounded_rectangle(((ANCHO - w) / 2 - 40, y, (ANCHO + w) / 2 + 40, y + 94), radius=20, fill=BLANCO)
    d.text(((ANCHO - w) / 2, y + 10), monto_txt, font=f, fill=MORADO_OSCURO)
    y += 94 + 40
    for i, linea in enumerate(lineas or []):
        y = _centrado(d, y, linea, _fuente(34 if i == 0 else 30, i == 0), TURQUESA if i == 0 else BLANCO) + 16
    _centrado(d, alto - 70, pie, _fuente(24, False), BLANCO)
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


AVATAR = os.path.join(os.path.dirname(__file__), "marca", "avatar.png")


def _pegar_avatar(im: Image.Image, y: int, lado: int) -> int:
    if os.path.exists(AVATAR):
        av = Image.open(AVATAR).convert("RGBA").resize((lado, lado), Image.LANCZOS)
        borde = Image.new("RGBA", (lado + 16, lado + 16), (0, 0, 0, 0))
        ImageDraw.Draw(borde).ellipse((0, 0, lado + 15, lado + 15), fill=BLANCO)
        borde.alpha_composite(av, (8, 8))
        im.paste(borde, ((ANCHO - lado - 16) // 2, y), borde)
    return y + lado + 16


def tarjeta_bienvenida(trato_nombre: str, femenino: bool, *, minutos: int, dias: int, numero: str,
                       pasos: list[tuple[str, str]], lema: str = "") -> bytes:
    """La primera imagen que recibe el cliente al darse de alta (Héctor 9:00): quién es su secretaria
    y los 3 pasos para empezar. Mismo estilo morado que las tarjetas de Yape."""
    alto = 1230
    im = Image.new("RGB", (ANCHO, alto), MORADO)
    d = ImageDraw.Draw(im)
    y = _pegar_avatar(im, 40, 250) + 22
    y = _centrado(d, y, "¡Bienvenida," if femenino else "¡Bienvenido,", _fuente(44), BLANCO) + 8
    y = _centrado(d, y, f"{mayuscula(trato_nombre)}!", _fuente(46), BLANCO) + 22
    y = _centrado(d, y, "Ya tienes tu Secretaria VIP", _fuente(34), TURQUESA) + 12
    y = _centrado(d, y, lema or f"Prueba gratis: {minutos} minutos por {dias} días", _fuente(28, False), BLANCO) + 30
    for i, (titulo, texto) in enumerate(pasos, 1):
        d.rounded_rectangle((50, y, ANCHO - 50, y + 150), radius=24, fill=BLANCO)
        d.ellipse((72, y + 22, 132, y + 82), fill=TURQUESA)
        f = _fuente(34)
        d.text((102 - d.textlength(str(i), font=f) / 2, y + 30), str(i), font=f, fill=BLANCO)
        d.text((152, y + 24), titulo, font=_fuente(30), fill=MORADO_OSCURO)
        fuente = _fuente(24, False)
        palabras, linea, yy = texto.split(), "", y + 66
        for p in palabras:   # salto de línea simple dentro del recuadro
            prueba = (linea + " " + p).strip()
            if d.textlength(prueba, font=fuente) > ANCHO - 230:
                d.text((152, yy), linea, font=fuente, fill=(60, 60, 60))
                linea, yy = p, yy + 30
            else:
                linea = prueba
        d.text((152, yy), linea, font=fuente, fill=(60, 60, 60))
        y += 170
    y += 6
    y = _centrado(d, y, "Tu secretaria", _fuente(26, False), BLANCO) + 6
    _centrado(d, y, numero, _fuente(48), BLANCO)
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def tarjeta_ordenes(trato_nombre: str) -> bytes:
    """La tarjetita que llega a las 9, 12, 3 y 6 (Héctor 15-dic): recuerda que puede darle órdenes por voz."""
    alto = 560
    im = Image.new("RGB", (ANCHO, alto), MORADO)
    d = ImageDraw.Draw(im)
    y = _pegar_avatar(im, 30, 150) + 18
    y = _centrado(d, y, f"{mayuscula(trato_nombre)}," if len(trato_nombre) < 30 else "Hola,", _fuente(30, False), BLANCO) + 8
    y = _centrado(d, y, "Darle órdenes a su secretaria", _fuente(42), TURQUESA) + 18
    y = _centrado(d, y, "Agende lo que guste o dé las directivas", _fuente(30, False), BLANCO) + 6
    y = _centrado(d, y, "que desea coordinar conmigo.", _fuente(30, False), BLANCO) + 26
    d.rounded_rectangle((90, y, ANCHO - 90, y + 76), radius=38, fill=BLANCO)
    _centrado(d, y + 18, "Mantenga presionado el micrófono y hábleme", _fuente(28), MORADO_OSCURO)
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


PIEL = (241, 194, 150)
PELO = (52, 36, 30)


def _operador(d: ImageDraw.ImageDraw, cx: int, y: int) -> int:
    """Un chico de dibujo animado con sus audífonos, como en un centro de llamadas (Héctor 23:45)."""
    # torso (camisa turquesa) y cuello
    d.chord((cx - 170, y + 250, cx + 170, y + 610), start=180, end=360, fill=TURQUESA)
    d.polygon([(cx - 40, y + 252), (cx, y + 300), (cx + 40, y + 252)], fill=BLANCO)
    d.rectangle((cx - 28, y + 205, cx + 28, y + 258), fill=PIEL)
    # orejas, cara y pelo
    d.ellipse((cx - 118, y + 105, cx - 78, y + 165), fill=PIEL)
    d.ellipse((cx + 78, y + 105, cx + 118, y + 165), fill=PIEL)
    d.ellipse((cx - 100, y + 20, cx + 100, y + 240), fill=PIEL)
    d.chord((cx - 104, y + 8, cx + 104, y + 150), start=180, end=360, fill=PELO)
    d.polygon([(cx - 100, y + 80), (cx - 40, y + 62), (cx + 10, y + 82), (cx + 60, y + 60), (cx + 102, y + 82),
               (cx + 100, y + 70), (cx - 100, y + 70)], fill=PELO)
    # ojos, cejas, mejillas y sonrisa
    for ox in (-40, 40):
        d.ellipse((cx + ox - 13, y + 118, cx + ox + 13, y + 148), fill=MORADO_OSCURO)
        d.ellipse((cx + ox - 4, y + 124, cx + ox + 4, y + 132), fill=BLANCO)
        d.line((cx + ox - 18, y + 104, cx + ox + 16, y + 100), fill=PELO, width=6)
        d.ellipse((cx + ox - 30 + (8 if ox > 0 else 0), y + 160, cx + ox - 6 + (8 if ox > 0 else 0), y + 176),
                  fill=(240, 160, 150))
    d.arc((cx - 38, y + 150, cx + 38, y + 205), start=20, end=160, fill=MORADO_OSCURO, width=7)
    # audífonos: vincha, almohadillas y micrófono (gris oscuro, para que resalten)
    neg, gris = (34, 34, 44), (120, 120, 140)
    d.arc((cx - 124, y - 4, cx + 124, y + 252), start=188, end=352, fill=neg, width=18)
    for x0 in (cx - 140, cx + 96):
        d.rounded_rectangle((x0, y + 96, x0 + 44, y + 180), radius=18, fill=neg)
        d.rounded_rectangle((x0 + 10, y + 108, x0 + 34, y + 168), radius=10, fill=gris)
    d.arc((cx - 124, y + 110, cx + 20, y + 228), start=95, end=178, fill=neg, width=9)
    d.ellipse((cx - 2, y + 206, cx + 26, y + 232), fill=neg)
    return y + 430


def tarjeta_recomiendame() -> bytes:
    """Héctor 15-dic 23:42–23:45: la imagen para recomendar. Un chico de dibujo animado con audífonos (centro de
    llamadas) y abajo «Recomiéndame». Es la misma para todos (no lleva datos de nadie) y no habla de besos ni
    rosas: eso va aparte, por texto, al WhatsApp del cliente."""
    lado = ANCHO
    im = Image.new("RGB", (lado, lado), MORADO)
    d = ImageDraw.Draw(im)
    d.ellipse((lado // 2 - 250, 60, lado // 2 + 250, 560), fill=(140, 60, 160))    # el «foco» detrás
    y = _operador(d, lado // 2, 90) + 40
    y = _centrado(d, y, "Recomiéndame", _fuente(92), TURQUESA) + 22
    _centrado(d, y, "Contesto tus llamadas cuando tú no puedes", _fuente(30, False), BLANCO)
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()
