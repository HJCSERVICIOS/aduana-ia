"""Perfiles por profesión (Héctor 15-dic: "hay que discriminar por profesión").

Cada profesión cambia cuatro cosas de la secretaria:
1. Cómo trata y nombra al profesional ("la doctora", "el ingeniero"). En Perú al psicólogo, al
   odontólogo y al abogado también se les dice "doctor(a)".
2. Qué motivos de llamada espera (para entender la intención y resumir el recado).
3. Qué datos extra pide (al ingeniero o al empresario le importa la empresa de quien llama).
4. Qué cuenta como urgente en ese rubro, además de las emergencias de vida.

Son SUPUESTOS para empezar: se ajustan con las primeras llamadas reales.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Perfil:
    clave: str
    titulo_m: str            # "doctor", "ingeniero"
    titulo_f: str            # "doctora", "ingeniera"
    motivos: tuple[str, ...]  # intenciones típicas de quien llama
    pedir_empresa: bool = False
    urgente: tuple[str, ...] = ()  # qué es urgente en este rubro (además de emergencias de vida)
    datos_extra: tuple[str, ...] = field(default=())  # qué más preguntar según el motivo

    def titulo(self, genero: str) -> str:
        return self.titulo_f if genero == "f" else self.titulo_m


PERFILES: dict[str, Perfil] = {p.clave: p for p in (
    Perfil("medico", "doctor", "doctora",
           ("pedir cita", "resultados de análisis", "receta o indicaciones", "seguimiento de tratamiento",
            "cambiar o cancelar cita", "consulta de precios o seguros"),
           urgente=("dolor fuerte", "fiebre alta en niño", "reacción al medicamento", "sangrado después de una operación"),
           datos_extra=("si es paciente nuevo o continuador",)),
    Perfil("psicologo", "doctor", "doctora",
           ("pedir sesión", "cambiar o cancelar sesión", "consulta de precios", "informe o constancia"),
           urgente=("crisis", "pensamientos de hacerse daño"),
           datos_extra=("si es paciente nuevo o continuador",)),
    Perfil("odontologo", "doctor", "doctora",
           ("pedir cita", "dolor de muela", "control u ortodoncia", "cambiar o cancelar cita", "presupuesto"),
           urgente=("dolor fuerte", "golpe en un diente", "hinchazón")),
    Perfil("abogado", "doctor", "doctora",
           ("estado de su caso o expediente", "audiencia o plazo", "consulta nueva", "entrega de documentos",
            "honorarios o pagos"),
           urgente=("detención", "notificación con plazo que vence", "embargo o desalojo hoy"),
           datos_extra=("número de expediente si lo tiene",)),
    Perfil("contador", "contador", "contadora",
           ("declaración a SUNAT", "planilla o boletas", "facturas o comprobantes", "constitución de empresa",
            "fiscalización o multa", "honorarios"),
           pedir_empresa=True,
           urgente=("fiscalización de SUNAT", "vencimiento hoy", "cuenta embargada"),
           datos_extra=("RUC o razón social",)),
    Perfil("ingeniero", "ingeniero", "ingeniera",
           ("repuestos o pedido de material", "avance de obra", "cotización o presupuesto", "falla de una máquina",
            "visita técnica", "pagos o valorizaciones"),
           pedir_empresa=True,
           urgente=("accidente en obra", "máquina parada", "paralización de obra"),
           datos_extra=("obra o proyecto", "qué equipo o repuesto")),
    Perfil("arquitecto", "arquitecto", "arquitecta",
           ("proyecto o planos", "licencia municipal", "avance de obra", "cotización", "reunión con cliente"),
           pedir_empresa=True, urgente=("problema en obra",), datos_extra=("obra o proyecto",)),
    Perfil("empresario", "señor", "señora",
           ("pedido de cliente", "proveedor", "pagos o cobranzas", "propuesta comercial", "reunión"),
           pedir_empresa=True, urgente=("pedido grande que se cae", "problema con un pago importante")),
    Perfil("otro", "señor", "señora", ("cita o reunión", "consulta", "recado personal")),
)}


def perfil(clave: str) -> Perfil:
    return PERFILES.get((clave or "").lower(), PERFILES["otro"])


def bloque_prompt(p: Perfil) -> str:
    extra = list(p.datos_extra) + (["de qué empresa llama"] if p.pedir_empresa else [])
    return "\n".join([
        f"PERFIL DE ESTE CLIENTE ({p.clave}):",
        "- Motivos que suelen llamar: " + "; ".join(p.motivos) + ".",
        ("- Pregunta también: " + "; ".join(extra) + ".") if extra else "",
        ("- Es URGENTE en este rubro (toma el mensaje como urgente): " + "; ".join(p.urgente) + ".") if p.urgente else "",
    ]).replace("\n\n", "\n")
