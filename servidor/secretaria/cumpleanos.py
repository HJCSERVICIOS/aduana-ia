"""Cumpleaños de familiares y amigos (Héctor 15-dic 22:53).

La secretaria los recuerda un día antes y el mismo día en la agenda de la mañana, y le va pidiendo
fechas de a pocos (una vez al día, en el primer «¿cómo vamos?») hasta tener una buena lista.
Órdenes: «el cumpleaños de mi mamá es el 3 de mayo», «cumpleaños de Juan Pérez: 5 de agosto».
"""
from __future__ import annotations

import re
from datetime import date, timedelta

MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre")
PEDIR_HASTA = 15      # cuando ya tiene 15 cumpleaños, deja de pedir


_ORDEN = re.compile(r"(?i)cumple(?:a[ñn]os)?\s+(?:de\s+)?(?P<quien>.+?)\s*(?:es\s+el|es|:|,|el)\s+"
                    r"(?P<dia>\d{1,2})\s+de\s+(?P<mes>" + "|".join(MESES) + "|setiembre)")
_ORDEN2 = re.compile(r"(?i)^\s*(?P<quien>(?:mi|su)\s+.+?|[A-ZÁÉÍÓÚ][\wáéíóúñ]+(?:\s+[A-ZÁÉÍÓÚ][\wáéíóúñ]+)*)\s*[,:]?\s*"
                     r"(?:el\s+)?(?P<dia>\d{1,2})\s+de\s+(?P<mes>" + "|".join(MESES) + "|setiembre)")


def leer(texto: str, suelto: bool = False) -> tuple[str, int, int] | None:
    """('su mamá', 3, 5). suelto=True acepta «mi mamá, el 3 de mayo» sin la palabra cumpleaños."""
    m = _ORDEN.search(texto or "") or (_ORDEN2.search(texto or "") if suelto else None)
    if not m:
        return None
    mes = m.group("mes").lower().replace("setiembre", "septiembre")
    dia, n = int(m.group("dia")), MESES.index(mes) + 1
    try:
        date(2024, n, dia)
    except ValueError:
        return None
    quien = re.sub(r"(?i)\bmis\b", "sus", re.sub(r"(?i)\bmi\b", "su", m.group("quien").strip(" ,.")))
    return quien, dia, n


def anotar(f, quien: str, dia: int, mes: int) -> str:
    f.cumpleanos = [c for c in f.cumpleanos if c.get("nombre", "").lower() != quien.lower()] + \
        [{"nombre": quien, "dia": dia, "mes": mes}]
    f.habilidades["cumpleanos"] = True
    return f"🎂 Cumpleaños de {quien}: {dia} de {MESES[mes - 1]} (le aviso un día antes y ese día)"


def lineas_de_hoy(cumples: list[dict], hoy: date) -> list[str]:
    manana = hoy + timedelta(days=1)
    salida = []
    for c in cumples:
        if (c["mes"], c["dia"]) == (hoy.month, hoy.day):
            salida.append(f"🎂 Hoy es el cumpleaños de {c['nombre']}. ¿Quiere que le mande un saludo de su parte?")
        elif (c["mes"], c["dia"]) == (manana.month, manana.day):
            salida.append(f"🎂 Mañana es el cumpleaños de {c['nombre']}.")
        elif (c["mes"], c["dia"]) == (2, 29) and (hoy.month, hoy.day) == (2, 28) and manana.month == 3:
            salida.append(f"🎂 Hoy es el cumpleaños de {c['nombre']} (29 de febrero).")
    return salida


def pedido(f) -> str:
    """La frase para ir pidiendo fechas de a pocos."""
    if len(f.cumpleanos) >= PEDIR_HASTA:
        return ""
    return (" Y para no olvidar a nadie: ¿me da el cumpleaños de algún familiar o amigo? Por ejemplo: "
            "«el cumpleaños de mi mamá es el 3 de mayo».")
