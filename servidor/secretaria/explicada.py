"""Las dos demos que se cuentan solas en el celular del VENDEDOR (Héctor 25-dic, 21:06).

  - DEMO 1, solo para el vendedor (con su clave): todo lo que dice para convencer y cerrar la venta, con argumentos y
    respuestas a las dudas; al final, sus comisiones.
  - DEMO 2, para el cliente: ve la app y su WhatsApp funcionando en un celular, con SU nombre y su profesión, como si ya
    la tuviera instalada. Sin cursos. También se abre sin clave en GET /app/demo, con un doctor de ejemplo.

Al terminar la 2, el cliente prueba la secretaria EN VIVO: esa es demo_viva.py.
Aquí no se guarda nada. Los montos y los días salen de las mismas constantes con que se cobra. Dibuja visor.html.

Una escena: {"parte", "titulo", "di" (lo que se oye y se lee), "ve": {"tipo", "datos"}}.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from . import comisiones, legal
from .activacion import DIAS_GARANTIA
from .bienvenida import codigo_desvio
from .cobro import DIAS_PERIODO
from .minutos import SEGUNDOS_GRATIS
from .modelos import INSCRIPCION, PLANES, Ficha, una_cita
from .tratamiento import de_quien

AQUI = Path(__file__).parent
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "setiembre", "octubre",
         "noviembre", "diciembre")
EJEMPLO = date(2027, 1, 5)      # el día en que activa el cliente del ejemplo de comisiones

# Lo que cambia según a quién se le muestra: cómo llama a su gente y qué recado dejaría.
_SALUD = ("paciente", "sus resultados ya están listos")
RUBROS = {
    "medico": _SALUD, "odontologo": ("paciente", "su corona ya está lista"),
    "psicologo": ("paciente", "su sesión pasó al jueves a las 5"), "abogado": ("cliente", "su sentencia sale el jueves"),
    "contador": ("cliente", "su declaración ya está presentada"), "ingeniero": ("cliente", "los planos salen el jueves"),
    "arquitecto": ("cliente", "los planos salen el jueves"),
}
OTRO = ("cliente", "su pedido sale el jueves")


def _s(x: float) -> str:
    return f"S/ {x:.2f}".replace(".", ",").removesuffix(",00")


def _dia(d: date) -> str:
    return f"{d.day} de {MESES[d.month - 1]}"


def _plan() -> dict:
    return next(p for p in PLANES.values() if p.get("principal"))


def _e(parte: str, titulo: str, di: str, dibujo: str, *datos) -> dict:
    return {"parte": parte, "titulo": titulo, "di": di, "ve": {"tipo": dibujo, "datos": list(datos)}}


# ---------------- DEMO 1: lo que dice el vendedor ----------------

def _dice(parte: str, titulo: str, di: str, *dialogo) -> dict:
    """Un diálogo: «yo» es el vendedor y «otro», su cliente."""
    return _e(parte, titulo, di, "dialogo", *dialogo)


def del_vendedor() -> dict:
    p, bono, resid = _plan(), comisiones.BONO_ALTA, comisiones.RESIDUAL
    mes, unico, total = _s(p["precio"]), _s(INSCRIPCION), _s(p["precio"] + INSCRIPCION)
    renueva = EJEMPLO + timedelta(days=DIAS_GARANTIA + DIAS_PERIODO)
    otros = [(f"{x['minutos']} minutos", _s(x["precio"])) for x in PLANES.values()
             if not x.get("prueba") and not x.get("principal")]
    a, b, c, d, e, f, g = ("Prepárese", "Abra la conversación", "Sus argumentos", "Muéstrela", "Responda sus dudas",
                           "Cierre la venta", "Sus comisiones")
    return {"titulo": "Demo 1: qué decir para vender", "boton": "Empezar", "escenas": [
        _e(a, "Qué vende usted",
           "Usted vende tranquilidad: una secretaria que contesta las llamadas de su cliente cuando él no puede, y le avisa "
           "por WhatsApp. Su cliente no cambia de número.", "pasos", "Lo llaman a su número de siempre",
           "Él no puede contestar", "Contesta su secretaria", "Le avisa por WhatsApp"),
        _e(a, "Lo que ella hace",
           "Apréndase estas cinco cosas: contesta con el nombre de su cliente, separa citas, da y recibe recados, avisa las "
           "emergencias y cada noche le manda el resumen de su día.", "lista", "📞 Contesta con su nombre", "🗓️ Separa citas",
           "📝 Da y recibe recados", "🚨 Avisa las emergencias", "📋 Resume su día"),
        _e(a, "Antes de entrar",
           "Averigüe el nombre y la profesión de su cliente. Vaya con el celular cargado, con internet y con volumen. Y elija "
           "un momento sin gente esperando.", "lista", "Su nombre y su profesión", "Celular cargado y con internet",
           "Volumen alto", "Un momento tranquilo"),
        _dice(b, "Empiece con una pregunta",
              "No empiece hablando de la aplicación. Salude, pida dos minutos y pregunte por las llamadas que pierde. Después, "
              "cállese y escuche.", ("yo", "Doctor, le robo dos minutos. ¿Cuántas llamadas pierde al día por estar en consulta?"),
              ("otro", "Uf, cuatro o cinco."), ("yo", "¿Y qué hacen esas personas cuando usted no contesta?")),
        _dice(b, "Que él mismo lo diga",
              "Deje que él se responda. Cuando su cliente dice en voz alta que esa gente se va a otro lado, ya entendió el "
              "problema. Usted solo lo confirma.", ("otro", "Supongo que llaman a otro."),
              ("yo", "Exacto. Cada una es un paciente que se va a la competencia. Mire esto.")),
        _dice(b, "Si le dice que está ocupado",
              "Es su mejor argumento: úselo. Si de verdad no puede, pídale una hora exacta y vuelva.",
              ("otro", "Ahora estoy ocupado."),
              ("yo", "Por eso vengo, doctor. Si alguien lo está llamando ahora, ¿quién le contesta?"),
              ("yo", "¿Vuelvo hoy a la una o a las seis?")),
        _dice(c, "La cuenta que convence",
              "Haga la cuenta con los números de él, no con los suyos. Por ejemplo, si cobra S/ 150 y pierde 5 pacientes a la "
              f"semana, son S/ 750. Su secretaria cuesta {mes} al mes.", ("yo", "¿Cuánto cobra usted por consulta?"),
              ("otro", "S/ 150."), ("yo", "Si pierde 5 a la semana, deja de ganar S/ 750."),
              ("yo", f"Su secretaria cuesta {mes} al mes.")),
        _dice(c, "Si es médico, odontólogo o psicólogo",
              "Hábleles de no interrumpir la consulta. Mientras atienden, ella separa la cita y ellos solo responden sí o no.",
              ("yo", "Usted no puede contestar con un paciente al frente. Ella sí: separa la cita y usted solo le dice sí o no.")),
        _dice(c, "Si es abogado o contador",
              "A ellos los llaman muchas veces para preguntar lo mismo. El argumento es el recado: lo dejan una vez y ella lo da "
              "por ellos.", ("yo", "¿Cuántas veces al día le preguntan cómo va su caso? Usted deja el recado una vez, y ella se "
                                   "lo da a esa persona cuando llama.")),
        _dice(c, "Si es ingeniero, arquitecto o tiene un negocio",
              "Ellos pierden llamadas en la obra, en la carretera o atendiendo. El argumento es el cliente nuevo que llamó una sola "
              "vez.", ("yo", "El cliente nuevo llama una vez. Si no le contestan, llama al siguiente. Con ella, alguien le "
                             "contesta.")),
        _e(d, "Ponga la Demo 2",
           "Toque Demo 2, escriba el nombre y la profesión de su cliente, y póngale el celular en la mano. Va a ver la "
           "aplicación funcionando con su propio nombre. No hable encima: deje que mire.", "pasos", "Toque «Demo 2»",
           "Escriba su nombre y profesión", "Dele el celular", "Quédese callado"),
        _dice(d, "Después, que la pruebe él",
              "Al terminar, toque «Que la pruebe ahora». Él le escribe o la llama y pide una cita. Escucharla contestar con su "
              "nombre es lo que vende.", ("yo", "Ahora pruébela usted. Escríbale como si fuera su paciente y pídale una cita."),
              ("otro", "¡Contesta con mi nombre!"), ("yo", "Así va a contestar desde hoy.")),
        _dice(e, "«Está caro»",
              "Nunca discuta el precio: vuelva a la cuenta. Un solo paciente que recupere puede pagarle el mes.",
              ("otro", "Está caro."), ("yo", f"Son menos de S/ 3 al día. Con un solo paciente que recupere, ya pagó el mes.")),
        _dice(e, "«Lo voy a pensar»",
              f"Pregunte qué le falta para decidirse y ofrézcale los {DIAS_GARANTIA} días de prueba. Dígale siempre las dos "
              f"partes: se devuelven los {mes} de su mes, y la activación asistida no se devuelve.",
              ("otro", "Lo voy a pensar."), ("yo", "¿Qué duda le queda?"),
              ("yo", f"Piénselo usándola: tiene {DIAS_GARANTIA} días. Si no le gusta, le devolvemos los {mes} de su mes. La "
                     f"activación asistida, de {unico}, no se devuelve.")),
        _dice(e, "«Ya tengo secretaria»",
              "No compita con esa persona: súmesela.", ("otro", "Ya tengo secretaria."),
              ("yo", "Qué bueno. ¿Y quién contesta cuando ella está en otra llamada o ya se fue? Esta la ayuda, no la "
                     "reemplaza.")),
        _dice(e, "«No sé de tecnología»",
              "Muéstrele que se maneja conversando por WhatsApp, y que usted se la deja lista.", ("otro", "Yo no sé de tecnología."),
              ("yo", "¿Usa WhatsApp? Entonces ya sabe usarla. Y yo se la dejo activada ahora mismo.")),
        _dice(e, "«¿Es un robot?»",
              "Diga siempre la verdad. Ella misma se presenta como asistente virtual.", ("otro", "¿Es un robot?"),
              ("yo", "Es una asistente virtual, y ella lo dice al contestar. Lo importante es que su cliente sí es atendido.")),
        _dice(e, "«¿Y mis datos?»",
              "Usted no ve las llamadas ni los recados de sus clientes, y puede decirlo con tranquilidad. La política de privacidad "
              "la lee él antes de aceptar.", ("otro", "¿Y mis datos?"),
              ("yo", "Yo no veo sus llamadas ni sus recados. Aquí está la Política de Privacidad: léala antes de aceptar.")),
        _e(e, "Lo que no debe prometer",
           "Lo que prometa de más termina en una devolución. La app es para Android; con iPhone la activa y la usa por WhatsApp. En "
           "una emergencia avisa, pero no pasa la llamada. Y el desvío de llamadas lo da el operador: pruébenlo juntos.", "lista",
           "❌ «Hay app para iPhone»", "❌ «Le pasa las emergencias»", "❌ «Le devuelven todo»", "❌ «Llamadas sin límite»"),
        _e(f, f"Diga el precio completo: {total}",
           f"Dígalo seguro y sin pedir disculpas. El plan principal cuesta {mes} al mes y trae {p['minutos']} minutos. Hoy se "
           f"suman {unico} de activación asistida, un pago único. En total, {total}. Desde el segundo mes paga solo {mes}.", "tabla",
           ("Su primer mes", mes), ("Activación asistida", unico), ("Total de hoy", total)),
        _e(f, "Si necesita más o menos minutos",
           "Ofrezca primero el plan principal y saque los otros solo si los necesita. A todos se les suma la activación asistida la "
           f"primera vez. El de {PLANES['ilimitado']['minutos']} minutos se llama ilimitado, y ese es su uso justo.", "tabla", *otros),
        _dice(f, "Pregunte y quédese callado",
              "No pregunte si le gustó: pregunte cuándo empieza. Después quédese callado. El primero que habla, pierde.",
              ("yo", "Doctor, ¿se la activo ahora o prefiere que empiece mañana temprano?"), ("otro", "Ahora, de una vez.")),
        _e(f, "Regístrelo y que pague",
           "Toque «Lo quiero» y complete sus datos. Él lee y marca que acepta los términos: eso no lo hace usted. Después paga con "
           "Yape y usted sube la captura.", "pasos", "Toque «Lo quiero»", "Él lee y acepta", "Él paga con Yape",
           "Usted sube la captura"),
        _e(f, "No se vaya sin activarla",
           "Al confirmarse el pago le llega un código por WhatsApp. Ayúdele a instalar la app, a poner el código y a pasar sus "
           "llamadas. Hagan una llamada de prueba. Su comisión se cuenta desde que él la activa.", "pasos", "Instale la app",
           "Ponga su código", "Active el desvío", "Hagan una llamada de prueba"),
        _dice(f, "Pida el siguiente cliente",
              "Un cliente contento le abre la próxima puerta. Pídale un nombre antes de irse.",
              ("yo", "Doctor, ¿qué colega suyo también pierde llamadas? ¿Le puedo decir que vengo de su parte?")),
        _e(g, f"Gana {_s(bono)} por cada venta",
           f"Por cada cliente nuevo que paga y activa, usted gana {_s(bono)}, con cualquier plan. Con 10 ventas en el mes, "
           f"son {_s(bono * 10)}.", "tabla", ("1 venta", _s(bono)), ("5 ventas", _s(bono * 5)), ("10 ventas", _s(bono * 10))),
        _e(g, f"Y {_s(resid)} por cada renovación",
           f"Cada vez que ese cliente vuelve a pagar su mes, usted gana {_s(resid)}, mientras siga pagando. Con 20 clientes que "
           f"renuevan, son {_s(resid * 20)} al mes. Las recargas de minutos no pagan comisión.", "tabla",
           ("5 renovaciones", _s(resid * 5)), ("10 renovaciones", _s(resid * 10)), ("20 renovaciones", _s(resid * 20))),
        _e(g, "Cuándo cobra",
           "Se le paga por Yape el 15 y el 30 de cada mes. Entran las ventas que ya pasaron el día "
           f"{comisiones.DIAS_BONO} y las renovaciones con {comisiones.DIAS_RESIDUAL} días. En febrero, el segundo pago es el "
           "último día del mes.", "tabla", ("Su cliente activa", _dia(EJEMPLO)),
           (f"Le yapean {_s(bono)}", _dia(comisiones.dia_de_pago(EJEMPLO + timedelta(days=comisiones.DIAS_BONO)))), ("Él renueva", _dia(renueva)),
           (f"Le yapean {_s(resid)}", _dia(comisiones.dia_de_pago(renueva + timedelta(days=comisiones.DIAS_RESIDUAL))))),
        _e(g, "Cuándo no se cobra",
           "Se le paga solo por los clientes que pagaron y que siguen suscritos el día del pago. Si uno canceló antes, esa "
           "comisión no se paga. Por eso conviene vender con la verdad y dejarla funcionando.", "lista",
           "❌ Canceló antes del día de pago",
           "❌ Pagó y nunca la activó", "✅ Si vuelve y se queda, usted la gana"),
        _e(g, "Vea su cuenta cuando quiera",
           "Escriba «mi cuenta» al WhatsApp de la empresa, desde su celular. Le responde cuánto ganó, cuánto ya puede cobrar "
           "y cómo van sus clientes. Listo: ya puede salir a vender.", "chat", ("yo", "mi cuenta"),
           ("ella", f"💼 Su cuenta del mes\n• 3 ventas: {_s(bono * 3)}\n• 4 renovaciones: {_s(resid * 4)}\n"
                    f"Total: {_s(bono * 3 + resid * 4)}")),
    ]}


# ---------------- DEMO 2: el cliente ve la app funcionando ----------------

def ficha_de_ejemplo() -> Ficha:
    return Ficha(cliente_id="demo", negocio="Carlos Concha", nombre="Carlos Concha", rubro="medico", tratamiento="doctor",
                 profesional="el doctor Carlos Concha", nombre_asistente="Laura")


def del_suscriptor(f: Ficha | None = None, numero: str = "") -> dict:
    """f: su nombre, su trato y su rubro. No se guarda ni se lee nada de la libreta."""
    f = f or ficha_de_ejemplo()
    p = _plan()
    quien, recado = RUBROS.get(f.rubro, OTRO)
    cita = "una cita" if f.rubro not in RUBROS else una_cita(f)          # una cita | una sesión | una reunión
    citas = {"una cita": "sus citas", "una sesión": "sus sesiones", "una reunión": "sus reuniones"}[cita]
    trato = f.profesional.removeprefix("el ").removeprefix("la ")
    trato = trato[:1].upper() + trato[1:]
    nueva = cita.removeprefix("una ").capitalize()
    mes, unico = _s(p["precio"]), _s(INSCRIPCION)
    total = _s(p["precio"] + INSCRIPCION)
    a, b, c = "Un día con su secretaria", "Empezar", "Su inversión"

    def cel(parte, titulo, di, que, hora, *lineas):
        return _e(parte, titulo, di, "celular", {"que": que, "hora": hora}, *lineas)

    return {"titulo": f"La secretaria {de_quien(f.profesional)}", "boton": "Empezar", "escenas": [
        cel(a, "Esta es su app, ya instalada",
            f"{trato}, así se ve su Secretaria VIP en su celular: activa y lista para contestar. Le mostramos cómo sería un día "
            "con ella.", "app", "8:58", ("titulo", f"Hola, {f.nombre}"),
            ("texto", f"En prueba: le quedan {DIAS_GARANTIA} días para desafiliarse y recuperar su mes."),
            ("boton", "Cambiar el nombre de mi secretaria"), ("boton", "Desafiliarme"), ("boton", "Ver cómo funciona")),
        cel(a, "9:00 · Le manda su agenda",
            f"Cada mañana recibe en su WhatsApp {citas} y las llamadas que tiene pendientes. Ya no depende de su memoria.", "wa", "9:00",
            ("ella", f"☀️ Buenos días, {trato}. Su agenda de hoy:\n🗓️ 11:00 {nueva} con Ana Ruiz\n📞 16:00 Llamar a Juan Pérez")),
        cel(a, "10:15 · Lo llaman y no puede contestar",
            f"Está atendiendo, manejando o sin señal. Es {'un paciente nuevo' if quien == 'paciente' else 'un cliente nuevo'}. Hoy, "
            "esa llamada se pierde.", "timbra", "10:15", ("nombre", "Juan García"), ("texto", "Llamada entrante")),
        cel(a, "Contesta su secretaria",
            f"La llamada pasa sola a su secretaria. Contesta con su nombre, avisa que puede ser grabada y separa {cita}.", "llamada",
            "10:15", ("ella", legal.saludo(f).replace(" y sus datos se tratan según nuestra Política de Privacidad", "")),
            ("otro", f"Juan García. Quiero {cita} para mañana."), ("ella", "Tengo a las 10:30. ¿Le parece bien?")),
        cel(a, "Le avisa al instante",
            "Al terminar la llamada, le llega el mensaje. Usted responde sí o no cuando se desocupa, y queda en su agenda.", "wa", "10:17",
            ("ella", f"{trato}, llamó Juan García y pidió {cita} para mañana a las 10:30. ¿Se la confirmo?"), ("yo", "Sí"),
            ("ella", "✅ Listo, queda en su agenda.")),
        cel(a, "11:40 · Usted deja un recado",
            "Dígale el recado una sola vez, escrito o con una nota de voz.", "wa", "11:40",
            ("yo", f"Si llama Rosa Díaz, dile que {recado}"), ("ella", "📝 Anotado. Se lo digo a Rosa Díaz cuando llame.")),
        cel(a, "12:20 · Y ella lo entrega",
            "Rosa llama, dice su nombre y recibe el recado, aunque llame de otro número. Usted no tuvo que interrumpir nada.", "llamada",
            "12:20", ("otro", "Soy Rosa Díaz."), ("ella", f"Señora Rosa, tengo un mensaje para usted: {recado}."),
            ("otro", "¡Qué buena noticia, gracias!")),
        cel(a, "15:50 · Le recuerda lo pendiente",
            f"Le avisa 10 minutos antes de sus llamadas y una hora antes de {citas}. Si prefiere otros tiempos, los cambia.", "aviso", "15:50",
            ("ella", "📞 Recuerde llamar a Juan Pérez a las 4 de la tarde.")),
        cel(a, "17:05 · Una emergencia",
            "Si alguien llama por un accidente o un hospital, le avisa enseguida, con el nombre y el número. Usted decide si devuelve la "
            "llamada.", "aviso", "17:05", ("ella", "🚨 EMERGENCIA. Llama Luis Ramos, 900 000 000: su papá tuvo un accidente.")),
        cel(a, "20:00 · Le cuenta su día",
            "De noche recibe el resumen: quién llamó, a qué hora y qué quería. También cuántos robots le cortó, sin gastar sus minutos.",
            "wa", "20:00", ("ella", f"📋 Resumen de hoy: 3 llamadas y 2 robots colgados.\n🗓️ 10:15 Juan García: {cita} mañana 10:30\n"
                                    "✅ 12:20 Rosa Díaz: recado entregado\n🚨 17:05 Luis Ramos: emergencia")),
        cel(a, "¿Se va de viaje?",
            "Dígaselo en una línea. Manda a todos al buzón, toma los recados y solo lo interrumpe por una emergencia.", "wa", "20:05",
            ("yo", "Estoy de vacaciones hasta el 5 de enero"),
            ("ella", "🌴 ¡Que descanse! Tomo los recados y solo le aviso las emergencias.")),
        _e(a, "Lo que gana su negocio",
           f"En un solo día no perdió {'un paciente' if quien == 'paciente' else 'un cliente'}, no se interrumpió, no se olvidó de nada y "
           f"dio una imagen seria. Todo desde su mismo número.", "lista", f"✅ Un {quien} que no se fue a otro lado",
           "✅ Trabajó sin interrupciones", "✅ No se olvidó de nada", "✅ Una imagen más seria"),
        cel(b, "1. La activa con su código",
            "Al pagar le llega un código por WhatsApp. Lo escribe en la app y queda activa. Su vendedor le ayuda.", "app", "Hoy",
            ("titulo", "Secretaria VIP"), ("campo", "987 654 321"), ("campo", "ABCD-2345"), ("fuerte", "Activar mi Secretaria VIP")),
        cel(b, "2. Le pasa sus llamadas",
            "Marca un código una sola vez. Desde ahí, las llamadas que usted no conteste pasan a ella. Se quita igual de fácil, cuando "
            "usted quiera.", "marcador", "Hoy", ("numero", codigo_desvio(numero) if numero else "**004*número#")),
        cel(b, "3. La configura conversando",
            "Le escribe «configurar» y conversan: elige si es mujer u hombre, su horario y qué hacer con cada tipo de llamada. Esa "
            "conversación es gratis.", "wa", "Hoy", ("yo", "configurar"), ("ella", "Llámeme y le pregunto cómo quiere que trabaje. "
                                                                                "Esta llamada es gratis.")),
        _e(c, f"Hoy paga {total}",
           f"Hoy paga {total}. Son {mes} de su primer mes, con {p['minutos']} minutos, y {unico} de activación asistida, un pago único. Desde el segundo mes "
           f"paga solo {mes}, por Yape.", "tabla", ("Su primer mes", mes), ("Activación asistida", unico), ("Total de hoy", total)),
        _e(c, "Usted ve en qué usa sus minutos",
           "Escríbale «minutos» y le da la cuenta. Los gastan las llamadas que atiende y sus avisos. No los gastan los robots, el buzón "
           f"ni las llamadas de menos de {SEGUNDOS_GRATIS} segundos.", "tabla", ("Llamadas que atiende", "Sí gastan"),
           ("Recordatorios y avisos", "Sí gastan"), ("Robots y buzón", "No gastan"),
           (f"Menos de {SEGUNDOS_GRATIS} segundos", "No gastan")),
        _e(c, f"Tiene {DIAS_GARANTIA} días para probarla",
           f"Si no le gusta, se desafilia dentro de los {DIAS_GARANTIA} días y le devolvemos los {mes} de su mes. La activación asistida no "
           "se devuelve.", "cuenta", f"{DIAS_GARANTIA} días de prueba", mes, "se le devuelven si no le gusta"),
    ]}


def visor() -> str:
    """El estilo y el programa que dibujan una demo; va dentro de las dos páginas."""
    return (AQUI / "visor.html").read_text(encoding="utf-8")


def pagina_suscriptor(numero: str = "") -> str:
    datos = json.dumps(del_suscriptor(numero=numero), ensure_ascii=False).replace("<", "\\u003c")
    return (AQUI / "explicada.html").read_text(encoding="utf-8").replace("<!--VISOR-->", visor()).replace("/*DEMO*/null", datos)
