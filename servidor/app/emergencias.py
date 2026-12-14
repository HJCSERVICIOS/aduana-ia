"""Números de emergencia: nunca se trolean, nunca se rechazan."""

from __future__ import annotations


def es_emergencia(numero: str, emergencias: list[str]) -> bool:
    """`numero` ya viene normalizado (solo dígitos, sin 51)."""
    d = "".join(c for c in (numero or "") if c.isdigit())
    if not d:
        return False
    if d in emergencias:
        return True
    # Con código de Lima delante (ej. 01105 o 1105) también cuenta.
    for prefijo in ("01", "1"):
        if d.startswith(prefijo) and d[len(prefijo):] in emergencias:
            return True
    return False
