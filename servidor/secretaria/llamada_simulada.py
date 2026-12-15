"""Llamada entrante CON VOZ para el simulador (Héctor 15-dic, 16:12: "que se trabaje como en la realidad, con audio").

En la VPS la llamada la conduce Gemini Live. Aquí se sigue el MISMO orden con un guion fijo: el navegador
lee en voz alta lo que dice la secretaria y quien llama responde hablando (micrófono) o escribiendo.
Al colgar, se registra con la misma lógica que una llamada real (minutos, recados, resumen, avisos).

Pasos: saludo con trato → nombre → apellido → (clave si el recado la pide) → recados y aviso del día →
motivo → "¿algo más?" → despedida. "Emergencia" en cualquier momento = se la pasa al cliente.
El jefe (llama desde su celular) da órdenes por voz; se usan las mismas órdenes que por WhatsApp.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field


_PREFIJOS = r"^(?:(?:hola|aló|alo|buenos dias|buenas tardes|buenas noches|buen dia|si|sí|ya|bueno)[\s,.!]*)*" \
            r"(?:(?:mi nombre es|me llamo|le habla|habla|soy|con)\s+)?"
_DESPEDIDA = re.compile(r"\b(nada mas|eso es todo|eso seria todo|no gracias|nada|chau|chao|adios|hasta luego|"
                        r"es todo|listo|ya esta|gracias nomas|no)\b")


def _llano(t: str) -> str:
    t = unicodedata.normalize("NFKD", (t or "").lower())
    return " ".join("".join(c for c in t if not unicodedata.combining(c) and (c.isalnum() or c.isspace())).split())


def leer_nombre(texto: str) -> str:
    """'Hola, soy Carmen Suárez' → 'Carmen Suárez'."""
    t = re.sub(_PREFIJOS, "", (texto or "").strip(" .,!¡¿?"), flags=re.IGNORECASE).strip(" .,!¡¿?")
    palabras = [p for p in re.split(r"[\s,.]+", t) if p and p[0].isalpha()][:4]
    return " ".join(p[:1].upper() + p[1:] for p in palabras)


def es_despedida(texto: str) -> bool:
    t = _llano(texto)
    return bool(t) and len(t.split()) <= 5 and bool(_DESPEDIDA.search(t))


@dataclass
class Llamada:
    cliente_id: str
    numero: str
    inicio: float                 # reloj real (segundos) para medir cuánto duró
    paso: str = "nombre"          # nombre | apellido | clave | motivo | mas | jefe | clave_jefe | fin
    nombre: str = ""
    mensajes: list[str] = field(default_factory=list)
    clave: str = ""
    urgente: bool = False
    dialogo: list[dict] = field(default_factory=list)
    terminada: bool = False
    jefe: bool = False
    id: str = ""

    def dice_ella(self, texto: str):
        self.dialogo.append({"de": "secretaria", "texto": texto})

    def dice_el(self, texto: str):
        self.dialogo.append({"de": "llama", "texto": texto})
