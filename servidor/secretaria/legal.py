"""Documentos legales de Secretaria VIP: dónde están, quién los aceptó y los avisos que se dicen (Héctor 25-dic).

Los textos se arman con herramientas/armar_legal_secretaria.py y quedan en servidor/public/. Nadie se registra
sin aceptarlos, y de cada aceptación queda qué versión fue, cuándo y por dónde: ante un reclamo, probar el
consentimiento nos toca a nosotros (artículo 9 del reglamento de la Ley 29733, DS 016-2024-JUS).
"""

from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path

from app.config import config

from .modelos import INSCRIPCION, Ficha

CARPETA = Path(__file__).resolve().parents[1] / "public"
VERSION = "2026-12-25-2"       # la misma de herramientas/legal_secretaria/datos.json (tests/test_legal_secretaria.py)
FALTA_ACEPTAR = "El cliente debe aceptar los Términos y Condiciones y la Política de Privacidad"

# Se dice ANTES de aceptar y de pagar (Héctor 25-dic). El mismo monto está en los Términos.
AVISO_INSCRIPCION = (f"💳 El primer pago es su mes más S/ {INSCRIPCION:.2f} de activación asistida, un pago único. Si se desafilia dentro de "
                     "los 7 días de prueba, se le devuelve el mes; la activación asistida no se devuelve.")

# Va pegado al saludo de TODA llamada, también si el cliente escribió el suyo: no se puede quitar.
AVISO_LLAMADA = "Esta llamada puede ser grabada y sus datos se tratan según nuestra Política de Privacidad."


def enlace(clave: str) -> str:
    """privacidad | terminos | contrato-encargo.pdf. Con el dominio propio: SECRETARIA_LEGAL_URL=https://secretariavip.com"""
    base = os.getenv("SECRETARIA_LEGAL_URL") or f"{config.secretaria_url_publica.rstrip('/')}/app"
    return f"{base.rstrip('/')}/{clave}"


def enlaces(contrato: bool = True) -> str:
    return (f"📋 Política de Privacidad: {enlace('privacidad')}\n"
            f"📋 Términos y Condiciones: {enlace('terminos')}"
            + (f"\n📄 Contrato de Encargo: {enlace('contrato-encargo.pdf')}" if contrato else ""))


def aceptar(ficha: Ficha, medio: str, ahora: datetime) -> None:
    """medio: quién lo confirmó y por dónde («app», «whatsapp», «vendedor MDP01»...). Se conservan las anteriores:
    la que marca el propio cliente vale más que la que confirmó su vendedor."""
    nueva = {"version": VERSION, "fecha": ahora.isoformat(timespec="seconds"), "medio": medio[:60]}
    ya = {(a.get("version"), a.get("medio")) for a in ficha.aceptaciones}
    if (VERSION, nueva["medio"]) not in ya:
        ficha.aceptaciones = [*ficha.aceptaciones, nueva]


_SI = {"sí", "si", "acepto", "aceptó", "confirmo"}
_JUNTO_AL_SI = _SI | {"ok", "claro", "señor", "señorita", "ya", "los", "ha", "he", "leído", "leido", "y", "aceptado"}


def dijo_que_si(texto: str) -> bool:
    """«sí», «Sí, acepto», «ok, sí». Solo si es TODO el mensaje: un «sí, pero…» no es aceptar."""
    palabras = set(re.findall(r"\w+", (texto or "").lower()))
    return bool(palabras & _SI) and palabras <= _JUNTO_AL_SI


def pregunta_al_vendedor(nombre: str) -> str:
    return (f"Antes de registrar al cliente, necesito que confirme:\n\n{enlaces(contrato=False)}\n\n{AVISO_INSCRIPCION}\n\n"
            f"¿El cliente {nombre} ha leído y aceptado estos documentos? Responda «sí» para continuar.")


def pregunta_al_cliente(nombre: str) -> str:
    return (f"{nombre}, antes de registrarlo, lea por favor:\n\n{enlaces(contrato=False)}\n\n{AVISO_INSCRIPCION}\n\n"
            "¿Los ha leído y los acepta? Responda «sí, acepto» para continuar.")


def saludo(ficha: Ficha, momento: str = "Buenos días") -> str:
    """Lo primero que oye quien llama: quién contesta, el aviso y su nombre."""
    from . import tratamiento
    return f"{tratamiento.saludo(ficha, momento)} {AVISO_LLAMADA} ¿Me dice su nombre, por favor?"


def mensaje_contrato(ficha: Ficha) -> dict:
    return {"cliente_id": ficha.cliente_id, "celular": ficha.movil, "documento": enlace("contrato-encargo.pdf"),
            "texto": "📄 Aquí tiene su Contrato de Encargo de Tratamiento de Datos. Guárdelo para sus registros.\n"
                     f"{enlace('contrato-encargo.pdf')}\n\n{enlaces(contrato=False)}\n\n"
                     "Al activar su Secretaria VIP confirma que los leyó y los acepta."}


def al_configurar(resumen: str) -> str:
    """Lo que le llega por WhatsApp al terminar la configuración."""
    return ("✅ ¡Configuración completada!\nSu secretaria ya está lista para atender sus llamadas.\n\n"
            f"{resumen}\n\n"
            "ℹ️ Importante: para entender la voz de las llamadas, sus órdenes y las fotos que nos manda usamos la "
            "inteligencia artificial de Google, que procesa esos datos en Estados Unidos.\n\n"
            f"{enlaces()}\n\nGuarde estos documentos para sus registros.")
