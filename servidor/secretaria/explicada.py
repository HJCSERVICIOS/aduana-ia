"""Las dos demos que EXPLICAN (Héctor 25-dic): se tocan «Empezar» y se cuentan solas, con voz y dibujos.

  - Para el VENDEDOR (pestaña «Aprender» de /vender): cómo funciona, qué hace, beneficios, cómo venderla, precio,
    registro y sus comisiones. Solo entra con su clave: el cliente no tiene por qué ver las comisiones.
  - Para el SUSCRIPTOR (GET /app/demo, sin clave): cómo funciona su secretaria. Sin cursos ni lecciones.

La demo EN VIVO, donde el cliente le habla a la secretaria, es otra: demo_viva.py.
Los montos y los días salen de las mismas constantes con que se cobra. El dibujo lo hace visor.html.

Una escena: {"parte", "titulo", "di" (lo que dice y se lee), "ve": (qué se dibuja, datos)}.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from . import comisiones
from .activacion import DIAS_GARANTIA
from .bienvenida import codigo_desvio
from .cobro import DIAS_PERIODO
from .minutos import SEGUNDOS_GRATIS
from .modelos import INSCRIPCION, PLANES

AQUI = Path(__file__).parent
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "setiembre", "octubre",
         "noviembre", "diciembre")
EJEMPLO = date(2027, 1, 5)      # el día en que activa el cliente del ejemplo de comisiones


def _s(x: float) -> str:
    return f"S/ {x:.2f}".replace(".", ",").removesuffix(",00")


def _dia(d: date) -> str:
    return f"{d.day} de {MESES[d.month - 1]}"


def _plan() -> dict:
    return next(p for p in PLANES.values() if p.get("principal"))


def _e(parte: str, titulo: str, di: str, dibujo: str, *datos) -> dict:
    return {"parte": parte, "titulo": titulo, "di": di, "ve": {"tipo": dibujo, "datos": list(datos)}}


# Los dibujos que comparten las dos demos: (quién, qué dice).
LLAMADA = (("ella", "Buenos días, soy la secretaria del doctor Carlos Concha. ¿Me dice su nombre, por favor?"),
           ("otro", "Soy Juan García. Quiero una cita."),
           ("ella", "Tengo mañana a las 10:30. ¿Le parece bien?"))
AVISO = (("ella", "🗓️ Juan García pide cita para mañana a las 10:30. ¿La confirmo?"), ("yo", "Sí"),
         ("ella", "Listo, queda en su agenda."))
RECADO = (("yo", "Si llama Juan García, dile que sus resultados ya están listos"),
          ("ella", "Anotado. Se lo digo a Juan García cuando llame."))
RECORDAR = (("yo", "Recuérdame llamar a Juan Pérez mañana a las 10"),
            ("ella", "📞 9:50 · Recuerde llamar a Juan Pérez a las 10 de la mañana."))
RESUMEN = (("ella", "📋 Resumen de hoy: 3 llamadas y 2 robots colgados.\n🗓️ 9:15 Juan García: cita mañana 10:30\n"
                    "📝 11:40 Rosa Díaz: que la llame\n✅ 16:05 Ana Ruiz: recado entregado"),)
EMERGENCIA = (("ella", "🚨 Llamó Rosa Díaz, 987 654 321: su papá tuvo un accidente. Usted decide si la llama."),)


def del_vendedor() -> dict:
    p, bono, resid = _plan(), comisiones.BONO_ALTA, comisiones.RESIDUAL
    total = p["precio"] + INSCRIPCION
    cobra = EJEMPLO + timedelta(days=comisiones.DIAS_BONO)
    renueva = EJEMPLO + timedelta(days=DIAS_GARANTIA + DIAS_PERIODO)
    cobra_r = renueva + timedelta(days=comisiones.DIAS_RESIDUAL)
    otros = [(f"{x['minutos']} minutos", _s(x["precio"])) for x in PLANES.values()
             if not x.get("prueba") and not x.get("principal")]
    a, b, c, d, e, f, g = ("Cómo funciona", "Qué hace", "Beneficios", "Cómo venderla", "Cuánto cuesta",
                           "Registrar y cobrar", "Sus comisiones")
    return {"titulo": "Aprenda a vender Secretaria VIP", "boton": "Empezar", "escenas": [
        _e(a, "Contesta cuando su cliente no puede",
           "Secretaria VIP contesta las llamadas de su cliente cuando él está ocupado, no responde o no tiene señal. "
           "Habla con el nombre de él, como una secretaria de verdad.", "llamada", *LLAMADA),
        _e(a, "Todo le llega a su WhatsApp",
           "Al terminar la llamada, su cliente recibe en su WhatsApp quién llamó y qué quería. Si piden una cita, "
           "ella se la consulta y él responde sí o no.", "chat", *AVISO),
        _e(a, "Su cliente no cambia de número",
           "Sus clientes lo siguen llamando al mismo número de siempre. Él marca una sola vez un código, y las llamadas "
           "que no contesta pasan a su secretaria.", "pasos", "Lo llaman a su número de siempre", "Él no puede contestar",
           "Contesta su secretaria", "Le avisa por WhatsApp"),
        _e(b, "Toma citas y recados",
           "Toma citas, anota recados y también los entrega. Si su cliente dejó un recado para Juan García, ella se lo da "
           "cuando Juan llama y dice su nombre, aunque llame de otro número.", "chat", *RECADO),
        _e(b, "Recuerda y resume",
           "Le recuerda sus llamadas y sus citas. En la mañana le manda su agenda, y a las 8 de la noche, el resumen "
           "de todo lo que pasó en el día.", "chat", *RESUMEN),
        _e(b, "Avisa las emergencias",
           "Si alguien llama por un accidente o un hospital, le avisa al instante por WhatsApp. No le pasa la llamada: "
           "él decide si la devuelve. Eso explíquelo bien, para no prometer de más.", "chat", *EMERGENCIA),
        _e(c, "A quién le sirve",
           "Le sirve a todo el que pierde clientes por no contestar: médicos, odontólogos, psicólogos, abogados, "
           "contadores, ingenieros, arquitectos y dueños de negocio.", "lista", "🩺 Médicos y odontólogos",
           "⚖️ Abogados y contadores", "📐 Ingenieros y arquitectos", "🏪 Dueños de negocio"),
        _e(c, "Usted vende clientes recuperados",
           "No venda una aplicación: venda clientes recuperados. Haga la cuenta con él. Por ejemplo, si su consulta cuesta "
           "S/ 150 y pierde 5 pacientes a la semana, deja de ganar S/ 750.", "cuenta", "5 pacientes × S/ 150", "S/ 750",
           "que deja de ganar en una semana"),
        _e(c, "Lo que él gana",
           "Trabaja sin interrupciones, no pierde llamadas, no se olvida de nada y da una imagen seria. "
           f"Todo por {_s(p['precio'])} al mes, menos de 3 soles al día.", "lista", "Trabaja sin interrupciones",
           "No pierde llamadas", "No se olvida de nada", "Da una imagen seria"),
        _e(d, "Primero, pregunte",
           "Empiece con una pregunta y escuche: Doctor, ¿cuántas llamadas pierde al día por estar en consulta? "
           "Que el número lo diga él.", "llamada", ("yo", "Doctor, ¿cuántas llamadas pierde al día por estar en consulta?"),
           ("otro", "Uf, cuatro o cinco."), ("yo", "Mire cómo las contestaría su secretaria.")),
        _e(d, "Después, que la pruebe él",
           "Entre a Demostración, escriba el nombre de su cliente y dele el celular. Que él mismo le escriba o la llame y "
           "pida una cita. Verla contestar con su nombre es lo que vende.", "pasos", "Toque «Demostración»",
           "Escriba su nombre y profesión", "Dele el celular", "Que pida una cita"),
        _e(d, "Si le dice que está caro",
           "Vuelva a la cuenta: ¿cuánto cobra usted por consulta? Con un solo paciente que recupere, el mes puede quedar "
           "pagado.", "llamada", ("otro", "Está caro."), ("yo", "¿Cuánto cobra usted por consulta?"), ("otro", "S/ 150."),
           ("yo", "Entonces, con un paciente que recupere, ya pagó el mes.")),
        _e(d, "Si tiene desconfianza",
           f"Dígale que tiene {DIAS_GARANTIA} días para probarla. Si no le gusta, se desafilia y le devolvemos los "
           f"{_s(p['precio'])} de su mes. Y dígale también que la activación asistida, de {_s(INSCRIPCION)}, no se devuelve.",
           "cuenta", f"{DIAS_GARANTIA} días de prueba", _s(p["precio"]), "se le devuelven si no le gusta"),
        _e(e, f"El primer pago es {_s(total)}",
           f"El plan principal cuesta {_s(p['precio'])} al mes y trae {p['minutos']} minutos. La primera vez se suman "
           f"{_s(INSCRIPCION)} de activación asistida, un pago único. En total, {_s(total)}. Desde el segundo mes paga solo "
           f"{_s(p['precio'])}.", "tabla", ("Su primer mes", _s(p["precio"])), ("Activación asistida", _s(INSCRIPCION)),
           ("Total de hoy", _s(total))),
        _e(e, "Hay otros planes",
           "También hay otros planes, según cuántos minutos necesite. A todos se les suma la activación asistida la primera "
           "vez. El ilimitado tiene un uso justo de "
           f"{PLANES['ilimitado']['minutos']} minutos al mes: dígalo antes de cobrar.", "tabla", *otros),
        _e(f, "Regístrelo y que pague con Yape",
           "Toque Registrar y ponga sus datos. Su cliente lee y marca que acepta los términos: eso lo hace él, no usted. "
           "Después escanea el QR con su Yape y usted sube la captura.", "pasos", "Llene sus datos",
           "Él lee y acepta", "Él paga con Yape", "Usted sube la captura"),
        _e(f, "Ayúdele a activarla",
           "Cuando el pago se confirma, a su cliente le llega un código por WhatsApp. Ayúdele a instalar la app y a poner "
           "ese código. No se vaya sin dejarla activada, porque su comisión se cuenta desde ese día.", "chat",
           ("ella", "🔑 Su código de activación: ABCD-2345"), ("yo", "ABCD-2345"), ("ella", "💜 ¡Bienvenido! Ya estoy activa.")),
        _e(g, f"Gana {_s(bono)} por cada venta",
           f"Por cada cliente nuevo que paga y activa, usted gana {_s(bono)}, con cualquier plan. Con 10 ventas en el mes, "
           f"son {_s(bono * 10)}.", "tabla", ("1 venta", _s(bono)), ("5 ventas", _s(bono * 5)), ("10 ventas", _s(bono * 10))),
        _e(g, f"Y {_s(resid)} por cada renovación",
           f"Además, cada vez que ese cliente vuelve a pagar su mes, usted gana {_s(resid)}, mientras siga pagando. Con 20 "
           f"clientes que renuevan, son {_s(resid * 20)} al mes. Las recargas de minutos no pagan comisión.", "tabla",
           ("5 renovaciones", _s(resid * 5)), ("10 renovaciones", _s(resid * 10)), ("20 renovaciones", _s(resid * 20))),
        _e(g, "Cuándo cobra",
           f"La venta le toca desde el día {comisiones.DIAS_BONO}, cuando ya pasaron los {DIAS_GARANTIA} días de prueba. La "
           f"renovación, {comisiones.DIAS_RESIDUAL} días después de que el cliente paga. Cada lunes la empresa le yapea lo "
           "que ya le toca.", "tabla", ("Su cliente activa", _dia(EJEMPLO)),
           (f"Le tocan {_s(bono)} desde el", _dia(cobra)), ("Él renueva", _dia(renueva)),
           (f"Le tocan {_s(resid)} desde el", _dia(cobra_r))),
        _e(g, "Cuándo no se cobra",
           f"Si el cliente se desafilia dentro de los {DIAS_GARANTIA} días, esa venta no paga comisión. Por eso conviene "
           "vender bien y dejarla funcionando.", "lista", f"❌ Se desafilia en los {DIAS_GARANTIA} días",
           "❌ Pagó y nunca la activó", "✅ Si vuelve y se queda, usted la gana"),
        _e(g, "Vea su cuenta cuando quiera",
           "Escriba «mi cuenta» al WhatsApp de la empresa, desde su celular. Le responde cuánto ganó, cuánto ya puede cobrar "
           "y cómo van sus clientes. Listo: ya puede salir a vender.", "chat", ("yo", "mi cuenta"),
           ("ella", f"💼 Su cuenta del mes\n• 3 ventas: {_s(bono * 3)}\n• 4 renovaciones: {_s(resid * 4)}\n"
                    f"Total: {_s(bono * 3 + resid * 4)}")),
    ]}


def del_suscriptor(numero: str = "") -> dict:
    p = _plan()
    desvio = codigo_desvio(numero) if numero else "**004*número#"
    a, b, c = "Cómo funciona", "Qué hace por usted", "Sus minutos y su pago"
    return {"titulo": "Así funciona su Secretaria VIP", "boton": "Empezar", "escenas": [
        _e(a, "Usted está ocupado y lo llaman",
           "Está en una consulta, manejando o sin señal, y suena su celular. Ya no pierde esa llamada: contesta su secretaria.",
           "pasos", "Lo llaman a su número de siempre", "Usted no puede contestar", "Contesta su secretaria",
           "Le avisa por WhatsApp"),
        _e(a, "Contesta con su nombre",
           "Saluda de su parte, avisa que la llamada puede ser grabada, pregunta quién llama y qué necesita, y lo atiende.",
           "llamada", *LLAMADA),
        _e(a, "Le avisa por WhatsApp",
           "Usted recibe el mensaje con lo que pasó. Si le piden una cita, ella se la consulta y usted responde sí o no.",
           "chat", *AVISO),
        _e(b, "Da sus recados",
           "Dígale el recado una vez, escrito o con una nota de voz. Cuando esa persona llame y diga su nombre, ella se lo da, "
           "aunque llame de otro número.", "chat", *RECADO),
        _e(b, "Recuerda por usted",
           "Pídale que le recuerde una llamada o una cita. Le avisa 10 minutos antes de sus llamadas y una hora antes de sus "
           "citas. Usted puede cambiar esos tiempos.", "chat", *RECORDAR),
        _e(b, "Avisa lo grave y corta a los robots",
           "Si alguien llama por un accidente o un hospital, le avisa al instante para que usted decida. Y a los robots que "
           "llaman para vender o cobrar, los corta.", "chat", *EMERGENCIA),
        _e(b, "Cada noche le cuenta su día",
           "A las 9 de la mañana le manda su agenda. A las 8 de la noche, el resumen: quién llamó, a qué hora y qué quería. "
           "Usted puede cambiar las horas.", "chat", *RESUMEN),
        _e(b, "Se adapta a usted",
           "La configura conversando: ella pregunta y usted responde. Elige si es mujer u hombre, su horario y qué hacer con "
           "cada tipo de llamada. Si se va de vacaciones, se lo dice y ella manda a todos al buzón, menos las emergencias.", "chat",
           ("yo", "Estoy de vacaciones hasta el 5 de enero"), ("ella", "🌴 ¡Que descanse! Tomo los recados y le aviso solo "
                                                               "las emergencias.")),
        _e(c, "Empezar toma tres pasos",
           "Primero, la activa con el código que le llega al pagar. Segundo, marca un código en su teléfono para pasarle las "
           "llamadas que no conteste. Tercero, le escribe «configurar» y conversa con ella. Esa conversación es gratis.",
           "pasos", "Active con su código", f"Marque {desvio}", "Escríbale «configurar»"),
        _e(c, "Usted ve en qué usa sus minutos",
           f"Su plan principal trae {p['minutos']} minutos al mes. Los gastan las llamadas que ella atiende y sus avisos. No "
           f"gastan los robots que corta, el buzón ni las llamadas de menos de {SEGUNDOS_GRATIS} segundos. Escríbale «minutos» "
           "y le da la cuenta.", "tabla", ("Llamadas que atiende", "Sí gastan"), ("Recordatorios y avisos", "Sí gastan"),
           ("Robots y buzón", "No gastan"), (f"Menos de {SEGUNDOS_GRATIS} segundos", "No gastan")),
        _e(c, "Cuánto paga",
           f"El primer mes paga {_s(p['precio'] + INSCRIPCION)}: {_s(p['precio'])} del mes y {_s(INSCRIPCION)} de activación "
           f"asistida, un pago único. Después, solo {_s(p['precio'])} al mes, por Yape.", "tabla",
           ("Su primer mes", _s(p["precio"])), ("Activación asistida", _s(INSCRIPCION)),
           ("Total de hoy", _s(p["precio"] + INSCRIPCION))),
        _e(c, f"Tiene {DIAS_GARANTIA} días para probarla",
           f"Si no le gusta, se desafilia dentro de los {DIAS_GARANTIA} días y le devolvemos los {_s(p['precio'])} de su mes. "
           "La activación asistida no se devuelve.", "cuenta", f"{DIAS_GARANTIA} días de prueba", _s(p["precio"]),
           "se le devuelven si no le gusta"),
    ]}


def visor() -> str:
    """El estilo y el programa que dibujan una demo; va dentro de las dos páginas."""
    return (AQUI / "visor.html").read_text(encoding="utf-8")


def pagina_suscriptor(numero: str = "") -> str:
    datos = json.dumps(del_suscriptor(numero), ensure_ascii=False).replace("<", "\\u003c")
    return (AQUI / "explicada.html").read_text(encoding="utf-8").replace("<!--VISOR-->", visor()).replace("/*DEMO*/null", datos)
