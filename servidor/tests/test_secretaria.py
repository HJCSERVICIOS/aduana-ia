"""Secretaria VIP: recados, agenda, minutos, ruteo con el portero y órdenes por WhatsApp."""

import asyncio
from datetime import datetime, timedelta

from app.portero import Decision
from secretaria import agenda, minutos
from secretaria.libreta import LibretaMemoria, clave_correcta, mismo_nombre
from secretaria.modelos import Ficha, Recado
from secretaria.ruteo import para_dialplan, rutear
from secretaria.whatsapp import interpretar
from zoneinfo import ZoneInfo

LIMA = ZoneInfo("America/Lima")
LUNES_8AM = datetime(2026, 12, 14, 8, 0, tzinfo=LIMA)  # lunes


def ficha(**kw):
    base = dict(cliente_id="abogado-1", negocio="Estudio Pérez", profesional="el doctor Pérez",
                horario={"lun": ["09:00-11:00"], "mar": ["09:00-10:00"]}, minutos_por_cita=30, plan="vip_59")
    return Ficha(**{**base, **kw})


def correr(coro):
    return asyncio.run(coro)


# ---------- recados ----------

def test_recado_por_nombre_y_apellido_desde_cualquier_numero():
    from secretaria.libreta import mismo_nombre_completo, nombre_completo

    assert mismo_nombre_completo("Juan García", "Juan García") and mismo_nombre_completo("señor Juan García", "juan garcia")
    assert mismo_nombre_completo("Juan García", "Juan Carlos García López")
    assert not mismo_nombre_completo("Juan García", "Juan Pérez") and not mismo_nombre_completo("Juan García", "Juan")
    assert mismo_nombre_completo("Ernesto (hijo)", "Ernesto García")
    assert not nombre_completo("Juan") and not nombre_completo("señor Juan") and nombre_completo("Juan García")
    lib = LibretaMemoria([ficha()])
    correr(lib.crear_recado(Recado("", "abogado-1", "Juan García", "sus análisis están para el miércoles")))
    assert len(correr(lib.recados_por_nombre("abogado-1", "Juan García"))) == 1
    assert correr(lib.recados_por_nombre("abogado-1", "Juan Pérez")) == []


def test_secretaria_pide_apellido_y_entrega_por_nombre():
    from secretaria.llamada import SesionSecretaria

    class P:
        def __init__(self, **a):
            self.arguments, self.res = a, None

        async def result_callback(self, r):
            self.res = r

    f = ficha(pase_directo=[{"nombre": "Luisa Torres (esposa)", "numero": ""}])
    lib = LibretaMemoria([f])
    correr(lib.crear_recado(Recado("", "abogado-1", "Juan García", "sus análisis están para el miércoles")))
    correr(lib.crear_recado(Recado("", "abogado-1", "Carmen Suárez", "su sentencia sale el jueves", clave="gato")))
    s = SesionSecretaria(cfg=None, libreta=lib, avisos=None)
    s.ficha, s.numero = f, "955000111"                        # número que nadie conoce

    def identificar(**a):
        p = P(**a)
        correr(s.h_identificar(p))
        return p.res

    assert "apellido" in identificar(nombre_completo="Juan")["pide"]
    r = identificar(nombre_completo="Juan García")
    assert "miércoles" in r["recados"][0] and s.nombre == "Juan García" and not r["pase_directo"]
    assert identificar(nombre_completo="Juan Pérez")["recados"] == "ninguno"
    assert "clave" in identificar(nombre_completo="Carmen Suárez")["pide"]
    assert identificar(nombre_completo="Carmen Suárez", respuesta_control="perro")["recados"] == "ninguno"
    assert "jueves" in identificar(nombre_completo="Carmen Suárez", respuesta_control="Gato")["recados"][0]
    s = SesionSecretaria(cfg=None, libreta=lib, avisos=None)      # otra llamada: por llamada hay tope de nombres
    s.ficha, s.numero = f, "955000112"
    assert identificar(nombre_completo="Luisa Torres")["pase_directo"]


def test_nombres_y_claves():
    assert mismo_nombre("señora Carmen", "Carmen Ríos")
    assert not mismo_nombre("señora Carmen", "señora Rosa")
    assert clave_correcta("Gato ", "gato") and not clave_correcta("perro", "gato") and not clave_correcta("", "")


def test_recado_por_numero_y_entrega_una_sola_vez():
    lib = LibretaMemoria([ficha()])

    async def flujo():
        r = await lib.crear_recado(Recado("", "abogado-1", "señora Carmen", "su sentencia sale el martes", "987654321"))
        assert [x.id for x in await lib.recados_para_numero("abogado-1", "987654321")] == [r.id]
        assert await lib.recados_para_numero("abogado-1", "999000111") == []
        assert await lib.marcar_entregado(r.id)
        assert await lib.marcar_entregado(r.id) is None
        assert await lib.recados_para_numero("abogado-1", "987654321") == []
    correr(flujo())


def test_recado_vencido_no_se_entrega():
    lib = LibretaMemoria([ficha()])

    async def flujo():
        await lib.crear_recado(Recado("", "abogado-1", "Carmen", "x", "987654321",
                                      vence=datetime.now(LIMA) - timedelta(hours=1)))
        assert await lib.recados_para_numero("abogado-1", "987654321") == []
    correr(flujo())


def test_recados_no_se_cruzan_entre_clientes():
    lib = LibretaMemoria([ficha(), ficha(cliente_id="medico-1")])

    async def flujo():
        r = await lib.crear_recado(Recado("", "abogado-1", "Carmen", "x", "987654321"))
        assert await lib.recados_para_numero("medico-1", "987654321") == []
        assert not await lib.borrar_recado("medico-1", r.id)
    correr(flujo())


# ---------- agenda ----------

def test_horarios_libres_respetan_horario_y_citas():
    f, lib = ficha(), LibretaMemoria([ficha()])

    async def flujo():
        libres = await agenda.horarios_libres(lib, f, LUNES_8AM, dias=2, maximo=10)
        assert [t.strftime("%a %H:%M") for t in libres] == ["Mon 09:00", "Mon 09:30", "Mon 10:00", "Mon 10:30",
                                                          "Tue 09:00", "Tue 09:30"]
        cita = await agenda.reservar(lib, f, libres[1], "Carmen", ahora=LUNES_8AM)
        assert cita and cita.fin - cita.inicio == timedelta(minutes=30)
        assert await agenda.reservar(lib, f, libres[1], "Otra", ahora=LUNES_8AM) is None  # ya ocupada
        libres2 = await agenda.horarios_libres(lib, f, LUNES_8AM, dias=1, maximo=10)
        assert libres[1] not in libres2 and len(libres2) == 3
    correr(flujo())


def test_no_ofrece_horas_pasadas_ni_inmediatas():
    f, lib = ficha(), LibretaMemoria([ficha()])
    libres = correr(agenda.horarios_libres(lib, f, LUNES_8AM.replace(hour=9, minute=10), dias=1))
    assert [t.strftime("%H:%M") for t in libres] == ["10:30"]


def test_decir_hora():
    assert agenda.decir_hora(datetime(2026, 12, 15, 15, 30, tzinfo=LIMA)) == "martes 15 a las 3:30 de la tarde"


# ---------- minutos ----------

def test_minutos_tope_y_aviso_al_80():
    f, lib = ficha(plan="vip_59"), LibretaMemoria([ficha()])

    async def flujo():
        assert (await minutos.saldo(lib, f)).plan_s == 45 * 60
        _, aviso = await minutos.registrar(lib, f, 10)  # menos de 15 s: gratis
        assert not aviso and (await minutos.saldo(lib, f)).usados_s == 0
        _, aviso = await minutos.registrar(lib, f, 48 * 60)
        assert aviso                                    # cruzó el 80 %
        _, aviso = await minutos.registrar(lib, f, 60)
        assert not aviso                                # se avisa una sola vez
        s, _ = await minutos.registrar(lib, f, 20 * 60)
        assert s.agotado and s.segundos_para_llamada() == 0
    correr(flujo())


# ---------- ruteo: portero de Aduana + Secretaria ----------

def test_ruteo():
    solo_sec, con_aduana = ficha(), ficha(productos=["secretaria", "aduana"])
    con_saldo = minutos.Saldo(0, 5400)
    sin_saldo = minutos.Saldo(5400, 5400)
    persona = Decision("ia", "persona que habla enseguida: recepción")
    spam = Decision("ia", "spam conocido: troleo con IA", spam=True)
    assert rutear(persona, None, None) is persona                          # cliente solo Aduana: igual
    assert rutear(persona, solo_sec, con_saldo).accion == "secretaria"
    assert rutear(persona, solo_sec, sin_saldo).accion == "buzon"
    assert rutear(spam, con_aduana, con_saldo).accion == "ia"              # tiene Aduana: se trolea
    assert rutear(spam, solo_sec, con_saldo).accion == "colgar"            # solo Secretaria: se cuelga
    for accion in ("pasar", "colgar"):
        assert rutear(Decision(accion, "x"), solo_sec, con_saldo).accion == accion
    assert para_dialplan(Decision("secretaria", ""), solo_sec) == "secretaria/abogado-1"
    assert para_dialplan(Decision("colgar", ""), solo_sec) == "colgar"


def test_portero_api_manda_a_la_secretaria():
    from fastapi.testclient import TestClient

    from app import main
    from app.config import config

    lib = LibretaMemoria([ficha(cliente_id=config.titular_id, habilidades={"horario": False})])
    main.estado["libreta"] = lib
    try:
        cli = TestClient(main.api)
        r = cli.get("/portero", params={"numero": "999111222", "hablo": 1, "ms": 1200})
        assert r.text == f"secretaria/{config.titular_id}"
        assert cli.get("/portero", params={"numero": "999111222", "hablo": 0, "ms": 6000}).text == "colgar"
        assert cli.get("/secretaria/movil", params={"cliente": config.titular_id}).status_code == 200
        lejos = TestClient(main.api, client=("8.8.8.8", 5000))
        assert lejos.get("/secretaria/movil", params={"cliente": config.titular_id}).status_code == 403
    finally:
        main.estado["libreta"] = None


def test_whatsapp_api_crea_recado_con_token(monkeypatch):
    from fastapi.testclient import TestClient

    from app import main
    from app.config import config

    monkeypatch.setattr(config, "api_token", "secreto")
    lib = LibretaMemoria([ficha()])
    main.estado["libreta"] = lib
    try:
        cli = TestClient(main.api)
        cuerpo = {"cliente_id": "abogado-1", "texto": "recado Carmen 987654321: su sentencia sale el martes"}
        assert cli.post("/secretaria/whatsapp", json=cuerpo).status_code == 401
        r = cli.post("/secretaria/whatsapp", json=cuerpo, headers={"X-Token": "secreto"})
        assert r.status_code == 200 and "Carmen" in r.json()["respuesta"]
        assert len(correr(lib.recados_para_numero("abogado-1", "987654321"))) == 1
        r = cli.post("/secretaria/whatsapp", json={"cliente_id": "abogado-1", "texto": "minutos"},
                     headers={"X-Token": "secreto"})
        assert "de 45 min" in r.json()["respuesta"]
    finally:
        main.estado["libreta"] = None


# ---------- órdenes por WhatsApp ----------

def test_ordenes_whatsapp():
    o = interpretar("recado Señora Carmen: tu sentencia sale el martes")
    assert o.tipo == "recado" and o.datos["para_nombre"] == "Señora Carmen" and o.datos["para_numero"] == ""
    o = interpretar("Recado Carmen 987 654 321: llamar mañana")
    assert o.datos["para_numero"] == "987654321" and o.datos["texto"] == "llamar mañana"
    o = interpretar("recado Carmen clave gato: listo")
    assert o.datos["clave"] == "gato" and o.datos["para_nombre"] == "Carmen"
    assert interpretar("aviso: en audiencia hasta las 3").datos["texto"] == "en audiencia hasta las 3"
    assert interpretar("recados").tipo == "listar"
    assert interpretar("borrar recado Carmen").datos["para_nombre"] == "Carmen"
    assert interpretar("hola").tipo == "desconocida"


def test_ficha_de_ejemplo_y_prompt():
    from pathlib import Path

    from secretaria.prompts import instrucciones

    lib = LibretaMemoria.desde_json(str(Path(__file__).resolve().parents[1] / "secretaria" / "fichas_ejemplo.json"))
    f = correr(lib.ficha("demo-abogado"))
    texto = instrucciones(f)
    assert "Estudio Jurídico Ejemplo" in texto and "asistente virtual" in texto and "sábados" in texto
    assert "soy la asistente virtual del doctor Pedro Ejemplo" in texto
    from secretaria.prompts import de_profesional
    assert de_profesional("la contadora Ana Ruiz") == "de la contadora Ana Ruiz"


# ---------- órdenes del jefe por voz (casos de Héctor) ----------

MARTES = datetime(2026, 12, 15, 7, 0, tzinfo=LIMA)


def test_ordenes_de_hector():
    from secretaria.ordenes import Orden, aplicar, es_pase_directo_por_nombre, es_pase_directo_por_numero

    f = ficha(movil="977725034", contactos={"Carmen Suárez": "987654321"})
    lib = LibretaMemoria([f])
    ordenes = [
        Orden("recado", nombre="Ernesto García", texto="el doctor le indica que pase el jueves por los resultados de sus análisis"),
        Orden("recado", nombre="Carmen Suárez", texto="la sentencia está para el jueves; el doctor la llamará el viernes"),
        Orden("llamar", nombre="Carmen Suárez", texto="llamar a Carmen Suárez por lo de su sentencia", fecha="2026-12-18"),
        Orden("pase_directo", nombre="Ernesto (hijo)"), Orden("pase_directo", nombre="María (hija)"),
        Orden("pase_directo", nombre="Luisa (esposa)", numero="+51 999 888 777"),
        Orden("cita", nombre="Juan Pérez", fecha="2026-12-16", hora="16:00", texto="revisar contrato"),
    ]
    hechas = correr(aplicar(lib, f, ordenes, ahora=MARTES))
    assert len(hechas) == 7 and not any("⚠️ No pude" in h for h in hechas)
    assert "⚠️" not in hechas[0]                                # nombre y apellido: basta
    assert "apellido" in correr(aplicar(lib, f, [Orden("recado", nombre="Carmen", texto="x")], ahora=MARTES))[0]
    carmen = correr(lib.recados_para_numero("abogado-1", "987654321"))
    assert carmen and "jueves" in carmen[0].texto              # número sacado de sus contactos
    assert "viernes 18 de diciembre" in hechas[2]
    assert es_pase_directo_por_numero(f, "999888777")["nombre"] == "Luisa (esposa)"
    assert es_pase_directo_por_nombre(f, "Ernesto") and not es_pase_directo_por_nombre(f, "Pedro")
    # Mandar después el contacto completa el pase directo
    correr(aplicar(lib, f, [Orden("contacto", nombre="Ernesto", numero="955111222")], ahora=MARTES))
    assert es_pase_directo_por_numero(f, "955111222")
    citas = correr(lib.citas_entre("abogado-1", MARTES, MARTES + timedelta(days=3)))
    assert citas[0].nombre == "Juan Pérez" and citas[0].inicio.hour == 16


def test_ordenes_con_fecha_pasada_o_mala_no_se_guardan():
    from secretaria.ordenes import Orden, aplicar

    lib = LibretaMemoria([ficha()])
    hechas = correr(aplicar(lib, ficha(), [Orden("llamar", texto="x", fecha="2026-12-01"),
                                           Orden("llamar", texto="y", fecha="el viernes")], ahora=MARTES))
    assert all("⚠️" in h for h in hechas) and not lib.tareas


def test_respuesta_de_gemini_se_lee_con_cuidado():
    from secretaria.voz import instruccion, leer_respuesta

    o = leer_respuesta('[{"tipo":"recado","nombre":"Carmen","texto":"hola"},{"tipo":"borrar_todo"},"x"]')
    assert [x.tipo for x in o] == ["recado"]
    assert leer_respuesta("no es json") == []
    assert "2026-12-15" in instruccion(ficha(), MARTES)


def test_ruteo_jefe_y_pase_directo():
    f = ficha(movil="977725034", pase_directo=[{"nombre": "Luisa (esposa)", "numero": "999888777"}])
    con, sin = minutos.Saldo(0, 5400), minutos.Saldo(5400, 5400)
    persona = Decision("ia", "persona")
    robot = Decision("colgar", "nadie habló en 6 s")
    assert rutear(persona, f, con, "999888777").accion == "directo"
    assert rutear(robot, f, con, "999888777").accion == "directo"      # su esposa aunque no hable rápido
    assert rutear(persona, f, sin, "977725034").accion == "secretaria"  # el jefe aunque no haya minutos
    assert rutear(robot, f, con, "955000111").accion == "colgar"
    assert para_dialplan(Decision("directo", ""), f) == "directo/abogado-1"


def test_resumen_diario_y_agenda():
    from secretaria.modelos import LlamadaDia, Tarea
    from secretaria.resumen import agenda_de_hoy, cuenta_de_minutos, resumen_del_dia

    f, lib = ficha(), LibretaMemoria([ficha()])
    hoy = MARTES.date()

    async def flujo():
        await lib.registrar_llamada(LlamadaDia("abogado-1", MARTES.replace(hour=9, minute=12), "987654321",
                                               "secretaria", "Carmen Suárez", "recado entregado", segundos=95))
        await lib.sumar_segundos("abogado-1", 95 + 40)
        await lib.registrar_llamada(LlamadaDia("abogado-1", MARTES.replace(hour=10), "999888777", "directo",
                                               detalle="pasó directo a tu celular"))
        await lib.registrar_llamada(LlamadaDia("abogado-1", MARTES.replace(hour=11), "955000111", "spam"))
        await lib.registrar_llamada(LlamadaDia("abogado-1", MARTES.replace(hour=12), "944", "secretaria",
                                               "Rosa Díaz", "mensaje: llámeme", urgente=True, segundos=40))
        await lib.crear_tarea(Tarea("abogado-1", "llamar a Carmen Suárez por su sentencia", hoy + timedelta(days=1)))
        texto = await resumen_del_dia(lib, f, hoy)
        assert "3 llamada(s) y 1 robot(s)" in texto and "09:12 Carmen Suárez — recado" in texto
        assert "987654321" not in texto                        # a nombre propio, no por número
        assert "10:00 999888777 (no dijo su nombre) — pasó directo a tu celular" in texto
        assert "min" not in texto                      # Héctor 15-dic: el resumen es solo llamadas y mensajes
        assert "URGENTE" in texto and "Mañana" in texto and "Carmen Suárez por su sentencia" in texto
        cuenta = await cuenta_de_minutos(lib, f, await lib.llamadas_del_dia("abogado-1", hoy))   # va aparte
        assert "09:12 Carmen Suárez: 1 min 35 s" in cuenta and "hoy usó 2 min 15 s en 2 llamada(s)" in cuenta
        assert "2 min 15 s de 45 min. Le quedan 42 min 45 s" in cuenta
        assert "Sin costo para usted:" in cuenta and "1 robot(s)/spam colgados" in cuenta and "1 pase(s) directo(s)" in cuenta
        assert "Buenos días, señor. Hoy martes 15 de diciembre no tiene compromisos" in await agenda_de_hoy(lib, f, hoy)
        manana = await agenda_de_hoy(lib, f, hoy + timedelta(days=1))
        assert "📞 llamar a Carmen" in manana
        assert await lib.marcar_tareas_hechas("abogado-1", "Carmen") == 1
        assert "no tiene compromisos" in await agenda_de_hoy(lib, f, hoy + timedelta(days=1))
    correr(flujo())


def test_programador_manda_una_sola_vez():
    from secretaria.modelos import LlamadaDia, Tarea
    from secretaria.resumen import revisar

    lib = LibretaMemoria([ficha(hora_resumen="20:00", hora_agenda="07:30")])
    enviados, ya = [], set()

    class Avisos:
        async def enviar(self, evento, datos):
            enviados.append(evento)

    # Día sin nada: no se manda (ni se cobra) ni agenda ni resumen vacíos.
    for minuto in (MARTES.replace(hour=7, minute=30), MARTES.replace(hour=20)):
        correr(revisar(lib, Avisos(), minuto, ya))
    assert enviados == []
    miercoles = MARTES + timedelta(days=1)
    correr(lib.crear_tarea(Tarea("abogado-1", "llamar a Carmen Suárez", miercoles.date())))
    correr(lib.registrar_llamada(LlamadaDia("abogado-1", miercoles.replace(hour=10), "944", "secretaria", "Rosa Díaz")))
    for minuto in (miercoles.replace(hour=7, minute=29), miercoles.replace(hour=7, minute=30),
                   miercoles.replace(hour=7, minute=30, second=40), miercoles.replace(hour=20)):
        correr(revisar(lib, Avisos(), minuto, ya))
    # sin ventana abierta, los minutos no van en un mensaje aparte (costaría otra plantilla): botón «Mis minutos»
    assert enviados == ["secretaria_agenda", "secretaria_resumen_diario"]


# ---------- emergencias ----------

def test_palabra_emergencia():
    from secretaria.emergencia import es_emergencia

    # Héctor 16-dic: solo detención, accidente, hospital, ambulancia y falla en obra
    assert es_emergencia("mi esposo tuvo un accidente") and es_emergencia("está en el hospital")
    assert es_emergencia("llamamos a la ambulancia") and es_emergencia("hay una falla en la obra")
    assert not es_emergencia("Mire señorita, es una emergencia, es urgente")      # lo diría un cobrador
    assert not es_emergencia("le llegó una notificación judicial") and not es_emergencia("tiene multas")
    assert not es_emergencia("no es una emergencia, solo quería una cita")
    assert not es_emergencia("quiero agendar una cita") and not es_emergencia("")


def test_emergencia_avisa_pero_no_pasa_la_llamada():
    """Héctor 15-dic 16:56: los cobradores dirían "emergencia" para que les contesten. Solo se avisa."""
    from secretaria.emergencia import es_emergencia
    from secretaria.llamada import SesionSecretaria

    class Avisos:
        def __init__(self):
            self.eventos = []

        async def enviar(self, evento, datos):
            self.eventos.append(evento)

    class Transporte:
        refer = None

        async def sip_refer(self, datos):
            self.refer = datos

    s = SesionSecretaria(cfg=None, libreta=LibretaMemoria([ficha()]), avisos=Avisos())
    s.ficha, s.numero, s.transport = ficha(movil="977725034"), "955000111", Transporte()
    correr(s.emergencia("mi esposo tuvo un accidente"))
    correr(s.emergencia("otra vez"))                      # una sola alerta
    assert s.transport.refer is None and not getattr(s, "transferida", False)
    assert s.urgente and s.avisos.eventos == ["secretaria_emergencia"]
    assert es_emergencia("a mi hijo lo detuvieron anoche", "abogado") and not es_emergencia("mi perro se cayó")


# ---------- perfiles por profesión y aviso de voz ----------

def test_perfiles_por_profesion():
    from secretaria.profesiones import bloque_prompt, perfil
    from secretaria.prompts import instrucciones

    assert perfil("psicologo").titulo("f") == "doctora" and perfil("ingeniero").titulo("f") == "ingeniera"
    assert perfil("abogado").titulo("m") == "doctor" and perfil("xyz").clave == "otro"
    assert "empresa" in bloque_prompt(perfil("ingeniero")) and "repuestos" in bloque_prompt(perfil("ingeniero"))
    assert "empresa" not in bloque_prompt(perfil("medico"))
    texto = instrucciones(ficha(rubro="ingeniero", profesional="el ingeniero Pedro Pérez"))
    assert "asistente virtual del ingeniero Pedro Pérez" in texto and "maquinaria" in texto


def test_aviso_de_voz_para_el_ingeniero_en_ruta():
    from secretaria.aviso_voz import guion, numero_hablado

    f = ficha(rubro="ingeniero", modo_aviso="inmediato", aviso_voz=True)
    m = {"nombre": "Juan Pérez", "empresa": "Repuestos Andinos", "celular": "987654321", "urgente": False,
         "resumen": "sus repuestos para la maquinaria pesada ya están en Lima; que lo llame para enviárselos"}
    t = guion(f, m, MARTES.replace(hour=10, minute=15))
    assert t == ("Ingeniero, lo llamó Juan Pérez, de la empresa Repuestos Andinos, a las 10:15. Me indica lo "
                 "siguiente: sus repuestos para la maquinaria pesada ya están en Lima; que lo llame para "
                 "enviárselos. Su número es 987 654 321.")
    t = guion(ficha(rubro="psicologo", genero="f"), {**m, "urgente": True, "empresa": ""}, MARTES)
    assert t.startswith("Es urgente. Doctora, la llamó Juan Pérez, a las")
    assert numero_hablado("+51 987654321") == "519 876 543 21"


def test_mensaje_inmediato_se_avisa_al_colgar():
    from secretaria.llamada import SesionSecretaria

    class Avisos:
        def __init__(self):
            self.eventos = []

        async def enviar(self, evento, datos):
            self.eventos.append((evento, datos))

    class P:
        def __init__(self, **a):
            self.arguments = a

        async def result_callback(self, r):
            pass

    async def flujo():
        s = SesionSecretaria(cfg=None, libreta=LibretaMemoria([ficha()]), avisos=Avisos())
        s.ficha = ficha(rubro="ingeniero", modo_aviso="inmediato")
        s.numero, s.nombre = "987654321", "Juan Pérez"
        await s.h_mensaje(P(mensaje="los repuestos llegaron", empresa="Repuestos Andinos",
                            resumen="sus repuestos ya están en Lima"))
        await asyncio.gather(*list(s._tareas))
        return s.avisos.eventos

    eventos = correr(flujo())
    assert eventos[0][0] == "secretaria_mensaje" and "Repuestos Andinos" in eventos[0][1]["texto"]
    assert eventos[0][1]["audio"] == ""          # sin voz pedida: solo texto



def test_aviso_de_viaje_a_chiclayo_y_lista_al_aterrizar():
    from secretaria.modelos import LlamadaDia
    from secretaria.ordenes import Orden, aplicar
    from secretaria.resumen import revisar

    f = ficha()
    lib = LibretaMemoria([f])
    salida = MARTES.replace(hour=15)
    texto = "el doctor está viajando a Chiclayo en avión; aterriza a las 9 de la noche"
    hechas = correr(aplicar(lib, f, [Orden("aviso", texto=texto, fecha="2026-12-15", hora="21:00")], ahora=salida))
    assert "Les diré a todos" in hechas[0] and "9 de la noche" in hechas[0]
    for h, quien in ((16, "Juan Pérez"), (17, "Lucho Díaz"), (19, "Carlos Ruiz")):
        correr(lib.registrar_llamada(LlamadaDia("abogado-1", MARTES.replace(hour=h), "9", "secretaria", quien,
                                                "le di su aviso; mensaje: que lo llame", segundos=60)))
    enviados = []

    class Avisos:
        async def enviar(self, evento, datos):
            enviados.append((evento, datos["texto"]))

    correr(revisar(lib, Avisos(), MARTES.replace(hour=20, minute=59), set()))
    assert enviados == [] and f.aviso_del_dia                     # todavía está en el avión
    correr(revisar(lib, Avisos(), MARTES.replace(hour=21), set()))
    evento, resumen = enviados[0]
    assert evento == "secretaria_fin_aviso" and "llamaron 3 persona(s)" in resumen
    assert "16:00 Juan Pérez" in resumen and "Lucho Díaz" in resumen and "Chiclayo" in resumen
    assert f.aviso_del_dia == ""                                   # se apagó solo



# ---------- cómo quiere que lo llamen (se cambia y se escucha desde el celular) ----------

def test_trato_elegido_por_el_cliente():
    from secretaria import tratamiento as tr

    f = ficha(profesional="", rubro="otro")
    assert tr.aplicar(f, tratamiento="señorita", nombre="María Suárez") == \
        "Buenos días, soy la asistente virtual de la señorita María Suárez."
    assert tr.aplicar(f, tratamiento="señor", nombre="Carlos Concha") == \
        "Buenos días, soy la asistente virtual del señor Carlos Concha."
    assert tr.aplicar(f, tratamiento="solo mi nombre", nombre="María Suárez") == \
        "Buenos días, soy la asistente virtual de María Suárez."
    assert tr.aplicar(f, profesion="ingeniera", tratamiento="ingeniera") == \
        "Buenos días, soy la asistente virtual de la ingeniera María Suárez."
    assert f.rubro == "ingeniero" and f.genero == "f"
    assert tr.aplicar(f, profesion="psicóloga", tratamiento="doctora").endswith("de la doctora María Suárez.")
    assert "doctora" in tr.opciones(f) and "solo mi nombre" in tr.opciones(f)
    try:
        tr.aplicar(f, tratamiento="el gran jefe de todos")
        assert False
    except ValueError as e:
        assert "señorita" in str(e)


def test_trato_desde_whatsapp_y_escuchar_saludo(monkeypatch):
    from fastapi.testclient import TestClient

    from app import main
    from app.config import config

    monkeypatch.setattr(config, "api_token", "secreto")
    f = ficha(profesional="Carlos Concha", rubro="otro", nombre="Carlos Concha")
    lib = LibretaMemoria([f])
    main.estado["libreta"] = lib
    try:
        cli = TestClient(main.api)

        def wsp(texto):
            return cli.post("/secretaria/whatsapp", json={"cliente_id": "abogado-1", "texto": texto},
                            headers={"X-Token": "secreto"}).json()

        assert "del señor Carlos Concha" in wsp("llámame señor")["respuesta"]
        assert "de Carlos Concha" in wsp("llámame por mi nombre")["respuesta"]
        r = wsp("escuchar saludo")
        assert "asistente virtual de Carlos Concha" in r["respuesta"] and "audio" in r
        assert "del señor Carlos Concha Ruiz" in (wsp("llámame señor"), wsp("mi nombre: Carlos Concha Ruiz"))[1]["respuesta"]
    finally:
        main.estado["libreta"] = None


def test_voz_del_aviso_usa_el_trato_elegido():
    from secretaria.aviso_voz import guion

    m = {"nombre": "Juan Pérez", "resumen": "llámelo", "urgente": False}
    assert guion(ficha(tratamiento="señorita", genero="f", nombre="María Suárez"), m, MARTES).startswith("Señorita, la llamó")
    assert guion(ficha(tratamiento="nombre", genero="f", nombre="María Suárez"), m, MARTES).startswith("María, la llamó")


# ---------- tareas con hora, recordatorios y minutos (Héctor 15-dic 7:47) ----------

def test_ordenes_con_hora_y_lugar():
    from secretaria.ordenes import Orden, aplicar

    f, lib = ficha(), LibretaMemoria([ficha()])
    ahora = LUNES_8AM

    async def flujo():
        r = await aplicar(lib, f, [
            Orden("llamar", nombre="Carmen Suárez", texto="llamar a la señora Carmen Suárez", fecha="2026-12-14", hora="15:00"),
            Orden("ir", nombre="Ernesto García", texto="almuerzo con Ernesto García", lugar="Vivaldi de Miraflores",
                  hora="13:00"),
            Orden("llamar", texto="llamar al banco", hora="07:00"),
        ], ahora)
        assert "hoy a las 3 de la tarde" in r[0] and "a las 2:50 de la tarde" in r[0]
        assert "Vivaldi de Miraflores" in r[1] and "a las 12 del mediodía" in r[1] and "una hora antes" in r[1]
        assert "ya pasó" in r[2]
        tareas = await lib.tareas_entre("abogado-1", ahora.date(), ahora.date())
        assert [(t.tipo, t.hora) for t in tareas] == [("llamar", "15:00"), ("ir", "13:00")]
    correr(flujo())


def test_recordatorios_descuentan_y_se_borran_al_pasar_la_hora():
    from secretaria.modelos import Tarea
    from secretaria.resumen import cuenta_de_minutos, revisar

    # nos escribió hace un rato: ventana de 24 h abierta, WhatsApp no cobra (fuera de ella serían +40 s c/u)
    f = ficha(hora_agenda="09:00", tratamiento="doctor", ultimo_mensaje=(LUNES_8AM - timedelta(hours=1)).isoformat())
    lib = LibretaMemoria([f])
    hoy = LUNES_8AM.date()
    enviados = []

    class Avisos:
        async def enviar(self, evento, datos):
            enviados.append((evento, datos.get("texto", "")))

    async def flujo():
        await lib.crear_tarea(Tarea("abogado-1", "llamar a la señora Carmen Suárez", hoy, hora="15:00"))
        await lib.crear_tarea(Tarea("abogado-1", "almuerzo con Ernesto García", hoy, hora="13:00", tipo="ir",
                                    lugar="Vivaldi de Miraflores"))
        ya = set()
        for h, m in ((9, 0), (11, 59), (12, 0), (12, 1), (14, 49), (14, 50), (14, 55), (15, 1)):
            await revisar(lib, Avisos(), LUNES_8AM.replace(hour=h, minute=m), ya)
        eventos = [e for e, _ in enviados]
        assert eventos == ["secretaria_agenda", "secretaria_recordatorio", "secretaria_recordatorio"]
        agenda_txt, ir, llamar = (t for _, t in enviados)
        assert agenda_txt.index("13:00") < agenda_txt.index("15:00")            # en orden de hora
        assert ir.startswith("🗓️ Doctor, tiene almuerzo con Ernesto García en Vivaldi de Miraflores a la 1 de la tarde")
        assert llamar == "📞 Doctor, recuerde llamar a la señora Carmen Suárez a las 3 de la tarde."
        # Pasada la hora, salen de la cola solos.
        assert await lib.tareas_entre("abogado-1", hoy, hoy) == []
        # Los 3 avisos descontaron 10 s cada uno y salen en el resumen.
        assert await lib.segundos_usados("abogado-1") == 30
        texto = await cuenta_de_minutos(lib, f, await lib.llamadas_del_dia("abogado-1", hoy))
        assert "3 recordatorio(s) por WhatsApp (30 s)" in texto
    correr(flujo())


def test_minutos_bajos_desglose_recarga_y_subir_plan():
    from secretaria.modelos import LlamadaDia

    f = ficha(plan="vip_59")
    lib = LibretaMemoria([f])

    async def flujo():
        for _ in range(13):
            await lib.registrar_llamada(LlamadaDia("abogado-1", datetime.now(LIMA), "9", "secretaria", segundos=150))
        await lib.sumar_segundos("abogado-1", 13 * 150)
        s, avisar = await minutos.registrar(lib, f, 3)          # llamada corta: no cobra, no cruza
        assert not avisar and s.queda_s == 750
        s, avisar = await minutos.registrar(lib, f, 240)
        assert avisar and s.avisar
        texto = await minutos.mensaje_minutos_bajos(lib, f, s, "Doctor")
        assert "se le están acabando sus minutos: le quedan 8 min 30 s" in texto
        assert "13 llamadas atendidas por la secretaria: 32 min 30 s" in texto
        assert "Recargar 30 min por S/34,90" in texto and "«recargar 30»" in texto
        assert "S/75,90: 57 min al mes (12 min más por solo S/16,00 más)" in texto and "menos dinero" in texto
        s = await minutos.recargar(lib, f, "30")
        assert s.plan_s == 75 * 60 and s.queda_s == 2310
    correr(flujo())
    assert interpretar("recargar 30").tipo == "recargar" and interpretar("Recargar 30").datos["paquete"] == "30"
    assert interpretar("subir plan").tipo == "subir_plan"


# ---------- configuración por voz (Héctor 15-dic 7:51) ----------

def test_configurar_por_voz():
    from secretaria import configuracion
    from secretaria.prompts import instrucciones

    f = ficha(nombre="", profesional="", rubro="otro")
    saludo = configuracion.elegir_trato(f, profesion="médica", genero="f", tratamiento_elegido="título",
                                        nombre="María Suárez")
    assert saludo == "Buenos días, soy la asistente virtual de la doctora María Suárez."
    assert configuracion.activar(f, "citas", False) == \
        "✅ Manejo su agenda: cada una de sus citas se la consulto antes de confirmarla"   # Héctor 22:20
    assert f.agendar == "consultar" and "que yo se la consulte antes" in \
        configuracion.oferta(configuracion.POR_CLAVE["citas"], f)
    configuracion.activar(f, "aviso_inmediato", True)
    assert f.modo_aviso == "inmediato" and f.aviso_voz
    g = ficha(rubro="ingeniero")                          # Héctor: el ingeniero agenda reuniones, no citas
    assert "reuniones" in configuracion.oferta(configuracion.POR_CLAVE["citas"], g)
    assert "de su plan" not in " ".join(configuracion.oferta(h, g) for h in configuracion.HABILIDADES)
    assert f.activa("citas") and f.activa("recordatorios")      # lo no preguntado queda activo
    assert "«dile»" in instrucciones(f)
    texto = configuracion.resumen(f)
    assert "doctora María Suárez" in texto and "se la consulto antes de confirmarla" in texto and "yo gestiono su agenda" in texto and "Emergencias" in texto
    guia = configuracion.instrucciones_configuracion(f)
    assert all(h.clave in guia for h in configuracion.HABILIDADES) and "¿Está de acuerdo?" in guia and "¿Puedo " not in guia
    assert interpretar("configurar").tipo == "configurar"


def test_habilidades_apagadas_no_mandan_avisos():
    from secretaria.modelos import Tarea
    from secretaria.resumen import revisar

    f = ficha(hora_agenda="09:00", habilidades={"recordatorios": False, "agenda_manana": False})
    lib = LibretaMemoria([f])
    enviados = []

    class Avisos:
        async def enviar(self, evento, datos):
            enviados.append(evento)

    async def flujo():
        await lib.crear_tarea(Tarea("abogado-1", "llamar a Carmen Suárez", LUNES_8AM.date(), hora="15:00"))
        ya = set()
        for h, m in ((9, 0), (14, 50), (15, 1)):
            await revisar(lib, Avisos(), LUNES_8AM.replace(hour=h, minute=m), ya)
        assert enviados == [] and await lib.segundos_usados("abogado-1") == 0
        assert await lib.tareas_entre("abogado-1", LUNES_8AM.date(), LUNES_8AM.date()) == []  # igual se borra
    correr(flujo())


def test_planes_de_hector_e_ilimitado():
    from secretaria.modelos import PLANES

    assert [(p["precio"], p["minutos"]) for k, p in PLANES.items() if k not in ("ilimitado", "por_pagar")] == [
        (0.00, 15), (59.90, 45), (75.90, 57), (79.90, 60), (99.90, 75)]
    f = ficha(plan="vip_99")
    assert minutos.plan_siguiente(f)[0] == "ilimitado"
    lib = LibretaMemoria([f])
    s = minutos.Saldo(65 * 60, 75 * 60)
    assert "plan ilimitado por S/400,00" in correr(minutos.mensaje_minutos_bajos(lib, f, s, "Doctor"))
    g = ficha(plan="ilimitado")
    texto = correr(minutos.mensaje_minutos_bajos(LibretaMemoria([g]), g, minutos.Saldo(800 * 60, 1000 * 60), "Doctor"))
    assert "uso justo" in texto and "recargar" not in texto


def test_prueba_gratis_15_min_7_dias():
    from secretaria.modelos import PLANES

    assert PLANES["prueba"]["minutos"] == 15 and "basico_29" not in PLANES
    f = ficha(plan="prueba", prueba_desde=LUNES_8AM.isoformat())
    lib = LibretaMemoria([f])
    assert correr(minutos.saldo(lib, f, LUNES_8AM + timedelta(days=6))).queda_s == 15 * 60
    vencida = correr(minutos.saldo(lib, f, LUNES_8AM + timedelta(days=7)))
    assert vencida.agotado                                     # a los 7 días, al buzón
    texto = correr(minutos.mensaje_minutos_bajos(lib, f, vencida, "Doctor"))
    assert "terminó la prueba gratis de su secretaria personal" in texto and "45 min al mes por S/59,90" in texto


# ---------- comisiones de vendedores (Héctor 15-dic 8:24) ----------

def test_comision_40_por_venta_y_5_por_renovacion():
    from secretaria import comisiones

    f = ficha(plan="prueba", vendedor="VM0001", negocio="Consultorio Pérez")
    movs = comisiones.calcular(f, "vip_79", 129.90, 50.0, LUNES_8AM)
    assert [(m.tipo, m.monto, m.pago_neto) for m in movs] == [("bono", 40.0, 42.37)]
    movs2 = comisiones.calcular(f, "vip_79", 79.90, 0, LUNES_8AM.replace(day=15))
    assert [(m.tipo, m.monto) for m in movs2] == [("residual", 5.0)]
    assert comisiones.calcular(f, "vip_79", 34.90, 0, LUNES_8AM, recarga=True) == []
    assert comisiones.calcular(f, "prueba", 0, 0, LUNES_8AM) == []           # la prueba no paga comisión
    assert comisiones.calcular(ficha(vendedor=""), "vip_79", 129.90, 50.0, LUNES_8AM) == []
    c = comisiones.cuenta(movs + movs2, comisiones.Vendedor("VM0001", "Juan Pérez"), "2026-12")
    assert c["doctores_nuevos"] == 1 and c["total"] == 45.0
    assert "llamadas" not in str(c) and "recado" not in str(c)               # privacidad
    assert comisiones.codigo_valido("vm 0001") == "VM0001"


def test_api_vendedor_registro_y_pago():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from secretaria.api import crear_router

    lib = LibretaMemoria([])
    eventos = []

    class Avisos:
        async def enviar(self, evento, datos):
            eventos.append((evento, datos))

    def autorizar(t):
        if t != "x":
            from fastapi import HTTPException
            raise HTTPException(401)

    app = FastAPI()
    app.include_router(crear_router({"libreta": lib, "avisos": Avisos()}, autorizar, lambda: None))
    cli, h = TestClient(app), {"x-token": "x"}
    assert cli.post("/secretaria/vendedores", json={"codigo": "vm-01", "nombre": "Juan Pérez",
                                                    "celular": "999"}, headers=h).json()["codigo"] == "VM-01"
    base = {"cliente_id": "dr-1", "negocio": "Consultorio Ríos", "nombre": "Ana Ríos", "tratamiento": "doctora",
            "rubro": "medico", "dni": "40123456", "movil": "987111222"}
    assert cli.post("/secretaria/fichas", json={"acepto_terminos": True, **base, "vendedor": "NOEXISTE"}, headers=h).status_code == 400
    assert cli.post("/secretaria/fichas", json={"acepto_terminos": True, **base, "vendedor": "vm-01"}, headers=h).status_code == 200
    f = correr(lib.ficha("dr-1"))
    assert f.plan == "prueba" and f.prueba_desde and f.vendedor == "VM-01"
    r = cli.post("/secretaria/pagos", json={"cliente_id": "dr-1", "plan": "vip_59", "monto": 109.90}, headers=h).json()
    assert r["plan"] == "vip_59" and [(c["tipo"], c["monto"]) for c in r["comisiones"]] == [
        ("bono", 40.0)]
    assert eventos[-1][0] == "secretaria_comision"
    assert eventos[-1][1]["texto"].startswith("💼 Juan Pérez, su doctora Ana Ríos ha cancelado S/109,90. Ganó S/40,00 por esta venta")
    cuenta = cli.get("/secretaria/vendedores/VM-01/cuenta", params={"mes": datetime.now(LIMA).strftime("%Y-%m")},
                     headers=h).json()
    assert cuenta["total"] == 40.0 and "Total del mes: S/40,00" in cuenta["texto"] and "Por liquidar más adelante: S/40,00" in cuenta["texto"]


def test_prueba_un_solo_dni_y_cobro_por_yape():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from secretaria import cobro
    from secretaria.api import crear_router

    lib, eventos = LibretaMemoria([]), []

    class Avisos:
        async def enviar(self, evento, datos):
            eventos.append((evento, datos))

    app = FastAPI()
    app.include_router(crear_router({"libreta": lib, "avisos": Avisos()}, lambda t: None, lambda: None))
    cli = TestClient(app)
    base = {"negocio": "Consultorio Ríos", "nombre": "Ana Ríos", "tratamiento": "doctora", "rubro": "medico",
            "movil": "987111222"}
    assert cli.post("/secretaria/fichas", json={"acepto_terminos": True, **base, "cliente_id": "dr-1"}).status_code == 400   # sin DNI
    assert cli.post("/secretaria/fichas", json={"acepto_terminos": True, **base, "cliente_id": "dr-1", "dni": "40123456"}).status_code == 200
    r = cli.post("/secretaria/fichas", json={"acepto_terminos": True, **base, "cliente_id": "dr-2", "dni": "40123456"})
    assert r.status_code == 409 and "ya usó su prueba" in r.text                  # una sola prueba por DNI
    f = correr(lib.ficha("dr-1"))
    # Paga por Yape: se la reconoce por su celular o por su nombre y apellido (sin códigos).
    for datos in ({"celular": "***222"}, {"nombre": "Ana Ríos"}):
        assert cobro.identificar([f], **datos) == [f]
    r = cli.post("/secretaria/pagos", json={"yape_nombre": "Ana Ríos", "plan": "vip_59", "monto": 109.90,
                                            "operacion": "OP1"}).json()
    assert r["plan"] == "vip_59" and r["pagado_hasta"]
    assert cli.post("/secretaria/pagos", json={"cliente_id": "dr-1", "plan": "vip_59", "monto": 59.90,
                                               "operacion": "OP1"}).status_code == 409   # mismo Yape dos veces
    # Recarga: suma minutos (sin vendedor no hay comisión).
    r = cli.post("/secretaria/pagos", json={"cliente_id": "dr-1", "recarga": "30", "monto": 34.90}).json()
    assert correr(minutos.saldo(lib, correr(lib.ficha("dr-1")))).plan_s == (45 + 30) * 60
    # Cobro: 3 días antes de vencer le llega la imagen del Yape con su monto y su código.
    f = correr(lib.ficha("dr-1"))
    vence = datetime.fromisoformat(f.pagado_hasta + "T09:00:00-05:00")
    hoy = (vence - timedelta(days=3)).date()
    assert cobro.toca_cobrar(f, hoy) and not cobro.toca_cobrar(f, hoy + timedelta(days=1))
    m = cobro.mensaje(f, "Doctora", hoy)
    assert "S/59,90" in m["texto"] and "captura" in m["texto"] and m["imagen"] and m["celular"] == "987111222"
    assert "código" not in m["texto"]
    assert cobro.vencido(f, vence.date() + timedelta(days=1))


def test_liquidacion_de_venta_y_renovacion():
    from datetime import date
    from secretaria import comisiones

    lib = LibretaMemoria([f := ficha(plan="vip_59", vendedor="VM0001")])
    movs = comisiones.calcular(f, "vip_59", 109.90, 50.0, LUNES_8AM) + comisiones.calcular(f, "vip_59", 59.90, 0, LUNES_8AM)
    assert [(m.tipo, m.monto, m.pagar_desde) for m in movs] == [
        ("bono", 40.0, date(2026, 12, 22)), ("residual", 5.0, date(2026, 12, 29))]
    correr(lib.registrar_movimientos(movs))
    assert correr(lib.marcar_comisiones_pagadas("VM0001", date(2026, 12, 21))) == (0, 0)
    assert correr(lib.marcar_comisiones_pagadas("VM0001", date(2026, 12, 22))) == (1, 40.0)
    assert correr(lib.marcar_comisiones_pagadas("VM0001", date(2026, 12, 29))) == (1, 5.0)


def test_yape_se_concilia_solo_con_captura_y_aviso():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from secretaria import comisiones, yape
    from secretaria.api import crear_router

    f = ficha(cliente_id="dr-9", nombre="Juan Guevara", profesional="el doctor Juan Guevara", tratamiento="doctor",
              movil="987654321", plan="vip_75", vendedor="MP01", pagado_hasta="2026-12-20")
    lib, eventos = LibretaMemoria([f]), []
    correr(lib.guardar_vendedor(comisiones.Vendedor("MP01", "María del Pilar", "955", trato="señorita")))

    class Avisos:
        async def enviar(self, evento, datos):
            eventos.append((evento, datos))

    app = FastAPI()
    app.include_router(crear_router({"libreta": lib, "avisos": Avisos()}, lambda t: None, lambda: None))
    cli = TestClient(app)
    # 1) Llega el aviso de Yape a la empresa.
    a = yape.leer_aviso("¡Te yapearon S/ 75.90! Juan Carlos Guevara Ríos", LUNES_8AM)
    assert a.monto == 75.90 and "Guevara" in a.nombre
    assert cli.post("/secretaria/yape/aviso", json={"texto": "¡Te yapearon S/ 75.90! Juan Carlos Guevara Ríos"}
                    ).json()["conciliados"] == []        # aún no llega la captura
    # 2) El doctor manda la captura desde su celular (aquí la "lectura" de Gemini ya hecha).
    correr(lib.guardar_yapeo(yape.Yapeo(75.90, "Juan C. Guevara R.", "987654321", "", datetime.now(LIMA), "captura")))
    hechos = _conciliar_para_prueba(cli)
    assert hechos and hechos[0]["plan"] == "vip_75" and "Su secretaria personal queda activa 30 días" in hechos[0]["al_doctor"] and "con 57 minutos" in hechos[0]["al_doctor"]
    comision = [d for e, d in eventos if e == "secretaria_comision"][-1]["texto"]
    assert comision.startswith("💼 Señorita María del Pilar, su doctor Juan Guevara ha cancelado S/75,90.")
    assert "Ganó S/5,00 por la renovación" in comision
    # Un monto que no es de ningún plan, o que paga otra persona: a revisar por una persona.
    assert yape.que_pago(f, 12.00) is None and yape.que_pago(f, 34.90) == ("recarga", "30")
    assert not yape.nombre_calza(f, yape.Yapeo(75.90, "Rosa Pérez"))


def _conciliar_para_prueba(cli):
    # Cualquier aviso nuevo dispara la conciliación de la captura pendiente.
    return cli.post("/secretaria/yape/aviso", json={"texto": "Te yapearon S/ 0.10 prueba"}).json()["conciliados"]


def test_cobro_con_codigo_interno_acepta_aunque_pague_un_familiar():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from secretaria import cobro, yape
    from secretaria.api import crear_router

    f = ficha(cliente_id="dr-7", nombre="Juan Guevara", tratamiento="doctor", movil="987654321", plan="vip_59",
              pagado_hasta="2026-12-20")
    lib, eventos = LibretaMemoria([f]), []

    class Avisos:
        async def enviar(self, evento, datos):
            eventos.append((evento, datos))

    app = FastAPI()
    app.include_router(crear_router({"libreta": lib, "avisos": Avisos()}, lambda t: None, lambda: None))
    cli = TestClient(app)
    ahora = datetime.now(LIMA)
    correr(lib.guardar_cobro(cobro.nuevo_cobro(f, ahora)))                  # le mandamos el QR con S/59,90
    correr(lib.guardar_yapeo(yape.Yapeo(59.90, "Rosa Guevara", "987654321", "", ahora, "captura")))
    hechos = cli.post("/secretaria/yape/aviso", json={"texto": "Te yapearon S/ 59.90 Rosa Guevara"}).json()
    assert hechos["conciliados"] and hechos["conciliados"][0]["plan"] == "vip_59"
    assert correr(lib.cobro_pendiente("dr-7", 59.90)) is None                # el cobro quedó pagado
    assert any(e == "secretaria_pago_recibido" for e, _ in eventos)


def test_tarjeta_de_yape_por_doctor(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from secretaria import cobro
    from secretaria.api import crear_router

    monkeypatch.setattr(cobro, "YAPE_QR_TEXTO", "PRUEBA-QR-NO-ES-EL-REAL")
    monkeypatch.setattr(cobro, "YAPE_NUMERO", "900000000")
    f = ficha(cliente_id="dr-5", nombre="Juan Guevara", profesional="el doctor Juan Guevara", plan="vip_75",
              pagado_hasta="2026-12-20")
    app = FastAPI()
    app.include_router(crear_router({"libreta": LibretaMemoria([f, ficha(cliente_id="dr-6", plan="prueba")])},
                                    lambda t: None, lambda: None))
    cli = TestClient(app)
    r = cli.get("/secretaria/cobro/dr-5/tarjeta.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content[:4] == b"\x89PNG"
    assert cli.get("/secretaria/cobro/dr-6/tarjeta.png").status_code == 400     # en prueba no se cobra
    assert cobro.mensaje(f, "Doctor", f.pagado_hasta and datetime(2026, 12, 17).date())["imagen"].endswith(
        "/dr-5/tarjeta.png")


def test_tarjeta_de_pago_confirmado():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from secretaria.api import crear_router

    f = ficha(cliente_id="dr-8", nombre="Juan Guevara", profesional="el doctor Juan Guevara", tratamiento="doctor",
              movil="987000111", plan="vip_75", pagado_hasta="2026-12-20")
    lib, eventos = LibretaMemoria([f]), []

    class Avisos:
        async def enviar(self, evento, datos):
            eventos.append((evento, datos))

    app = FastAPI()
    app.include_router(crear_router({"libreta": lib, "avisos": Avisos()}, lambda t: None, lambda: None))
    cli = TestClient(app)
    assert cli.get("/secretaria/pago/dr-8/confirmacion.png").status_code == 404          # aún sin pagos
    cli.post("/secretaria/pagos", json={"cliente_id": "dr-8", "plan": "vip_75", "monto": 75.90})
    ev = [d for e, d in eventos if e == "secretaria_pago_recibido"][-1]
    assert ev["imagen"] == "/secretaria/pago/dr-8/confirmacion.png"
    r = cli.get(ev["imagen"])
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
    cli.post("/secretaria/pagos", json={"cliente_id": "dr-8", "recarga": "30", "monto": 34.90})
    assert cli.get("/secretaria/pago/dr-8/confirmacion.png").status_code == 200


def test_tarjetas_usan_el_trato_y_nombre_del_registro():
    """Héctor 8:53: ingeniero → 'ingeniero', arquitecta → 'arquitecta', nunca 'doctor' a quien no lo es."""
    from secretaria import cobro, tratamiento
    ing = ficha(nombre="", profesional="", tratamiento="")
    tratamiento.aplicar(ing, tratamiento="ingeniero", nombre="Juan Guevara", profesion="ingeniero")
    assert cobro.trato_tarjeta(ing) == "ingeniero Juan Guevara"
    arq = ficha(nombre="", profesional="", tratamiento="", genero="f")
    tratamiento.aplicar(arq, tratamiento="arquitecta", nombre="María del Pilar Suárez Vásquez", profesion="arquitecto")
    assert cobro.trato_tarjeta(arq) == "arquitecta María del Pilar Suárez Vásquez"
    solo = ficha(nombre="", profesional="", tratamiento="")
    tratamiento.aplicar(solo, tratamiento="nombre", nombre="Pedro Pérez")
    assert cobro.trato_tarjeta(solo) == "Pedro Pérez"
    for f in (ing, arq, solo):
        assert "doctor" not in cobro.trato_tarjeta(f)


# ---------- flujo completo (simulador) ----------

def test_recado_con_para_y_elegir_plan_por_whatsapp():
    o = interpretar("recado para Carmen Suárez: su sentencia sale el martes")
    assert o.datos["para_nombre"] == "Carmen Suárez"
    assert interpretar("plan 75").datos == {"plan": "vip_75"}
    assert interpretar("quiero el plan vip 99").datos == {"plan": "vip_99"}
    assert interpretar("ilimitado").tipo == "elegir_plan"


def test_minutos_por_periodo_pagado_no_por_mes():
    from datetime import datetime as dt
    from secretaria.libreta import LIMA
    f = ficha(plan="vip_59", pagado_hasta="2027-01-21")
    clave, desde = minutos.periodo(f, dt(2026, 12, 28, 10, tzinfo=LIMA))
    assert clave == "2026-12-22" and desde.date().isoformat() == "2026-12-22"
    # pagó por adelantado (vence el 20/02): el 28/12 sigue corriendo el período del 22/12
    f.pagado_hasta = "2027-02-20"
    assert minutos.periodo(f, dt(2026, 12, 28, 10, tzinfo=LIMA))[0] == "2026-12-22"
    p = ficha(plan="prueba", prueba_desde="2026-12-15T09:00:00-05:00")
    assert minutos.periodo(p)[0] == "prueba-2026-12-15"


def test_simulador_recorrido_completo():
    """Prueba gratis → fin de prueba → plan 75 por Yape → recarga → comisiones → pago a la vendedora."""
    from fastapi.testclient import TestClient
    from secretaria import cobro, simulador
    viejo = (cobro.YAPE_QR_TEXTO, cobro.YAPE_QR, cobro.YAPE_NUMERO)
    simulador._qr_de_ejemplo()
    try:
        c = TestClient(simulador.crear_app())
        ok = lambda r: (r.status_code == 200) or print(r.text)  # noqa: E731
        assert ok(c.post("/secretaria/vendedores", json={"codigo": "MDP01", "nombre": "María del Pilar Rojas",
                                                          "celular": "955111222", "trato": "señorita"}))
        assert ok(c.post("/secretaria/fichas", json={
            "acepto_terminos": True, "cliente_id": "cli-1", "negocio": "Juan Guevara", "nombre": "Juan Guevara", "rubro": "ingeniero",
            "tratamiento": "ingeniero", "movil": "987654321", "dni": "41234567", "vendedor": "MDP01", "plan": "prueba"}))
        # configuración por voz (gratis)
        r = c.post("/simulador/configurar", json={"cliente_id": "cli-1"}).json()
        for t in ("Ana", "Ríos", "sí", "femenina", "que se llame Laura", "soy ingeniero", "no tengo", "ingeniera", "sí", "todas",
                  "de a pocos", "sí", "no", "sí", "después",
                  "María del Carmen tiene cita médica el jueves a las 10", "no, nada más"):
            r = c.post("/simulador/configurar", json={"cliente_id": "cli-1", "texto": t}).json()
        assert r["terminada"]
        textos = " ".join(x["texto"] for x in r["dialogo"])
        assert "Señora Ana Ríos, ¿es correcto su nombre?" in textos and "profesión libre" in textos
        assert "me llamo Laura" in textos and "decir «Secretaria» y su orden" in textos
        assert "Perfecto, anotado: ingeniera." in textos   # Héctor 23:34: el género lo da su nombre
        assert "¿Cuál es su especialidad?" in textos and "voz masculina o voz femenina" in textos
        assert "¿Me dice su nombre" not in textos and "reuniones" in textos and "No le paso la llamada" in textos
        assert "de 8 de la mañana a 6 de la tarde" in textos and "control total" in textos and "confidencialidad" in textos
        assert "¿Algo más o damos por terminada la configuración?" in textos
        assert "María del Carmen tiene cita" in textos
        c.post("/simulador/whatsapp", json={"cliente_id": "cli-1", "texto": "recado para Carmen Suárez: sale el martes"})
        g = c.post("/simulador/llamada", json={"cliente_id": "cli-1", "numero": "944333222", "nombre": "Carmen Suárez",
                                                "segundos": 75, "mensaje": "que me llame"}).json()["guion"]
        assert any("ingeniera Ana Ríos" in x for x in g) and any("sale el martes" in x for x in g)
        e = c.get("/simulador/estado").json()
        assert "944333222" not in e["chats"]                 # nunca se le escribe a quien llamó
        # la configuración no se cobró; 75 s de llamada + 40 s del «recibí su mensaje» (activó todas)
        assert e["clientes"][0]["usados"] == "1 min 55 s"
        c.post("/simulador/reloj", json={"dias": 7})
        e = c.get("/simulador/estado").json()
        textos = [m["texto"] for m in e["chats"]["987654321"]]
        assert any("prueba gratis" in t and "«plan 75»" in t for t in textos)
        assert e["clientes"][0]["agotado"]                    # prueba vencida → buzón
        c.post("/simulador/whatsapp", json={"cliente_id": "cli-1", "texto": "plan 75"})
        tarjeta = c.get("/secretaria/cobro/cli-1/tarjeta.png")
        assert tarjeta.status_code == 200 and tarjeta.content[:4] == b"\x89PNG"
        c.post("/simulador/yape/captura", json={"cliente_id": "cli-1", "monto": "125.90"})
        c.post("/simulador/yape/aviso", json={"monto": "125.90", "nombre": "Ana Ríos"})
        e = c.get("/simulador/estado").json()
        cli = e["clientes"][0]
        assert cli["plan"] == "vip_75" and not cli["agotado"] and cli["queda"] == "57 min 00 s"
        c.post("/simulador/whatsapp", json={"cliente_id": "cli-1", "texto": "recargar 30"})
        c.post("/simulador/yape/aviso", json={"monto": "34.90", "nombre": "Ana Ríos"})
        c.post("/simulador/yape/captura", json={"cliente_id": "cli-1", "monto": "34.90"})
        e = c.get("/simulador/estado").json()
        assert e["clientes"][0]["queda"] == "87 min 00 s"
        vend = [m["texto"] for m in e["chats"]["955111222"]]
        assert any("su ingeniera Ana Ríos ha cancelado S/125,90" in t and "S/40,00 por esta venta" in t for t in vend)
        c.post("/simulador/reloj", json={"dias": 16})
        por = c.get("/secretaria/vendedores/MDP01/por-pagar").json()
        assert por["total"] > 10
        c.post("/secretaria/vendedores/MDP01/liquidar")
        e = c.get("/simulador/estado").json()
        assert any("le acabamos de yapear" in m["texto"] for m in e["chats"]["955111222"])
        assert any("Hoy toca yapear a los vendedores" in m["texto"] for m in e["chats"]["empresa"])
    finally:
        cobro.YAPE_QR_TEXTO, cobro.YAPE_QR, cobro.YAPE_NUMERO = viejo
        simulador._ADELANTO[0] = simulador.timedelta(0)


def test_bienvenida_al_registrarse():
    from secretaria import bienvenida
    f = ficha(nombre="Ana Ríos", profesional="la doctora Ana Ríos", tratamiento="doctora", genero="f", plan="prueba",
              movil="911111111")
    m = bienvenida.mensaje(f, "01 640 9000", "doctora")
    assert m["celular"] == "911111111" and "¡Bienvenida, doctora!" in m["texto"] and "**004*016409000#" in m["texto"]
    assert bienvenida.tarjeta_png(f, "01 640 9000")[:4] == b"\x89PNG"


def test_vendedor_da_de_alta_por_whatsapp():
    from fastapi.testclient import TestClient
    from secretaria import simulador
    simulador._qr_de_ejemplo()
    c = TestClient(simulador.crear_app())
    c.post("/secretaria/vendedores", json={"codigo": "MDP01", "nombre": "María del Pilar", "celular": "955111222"})
    r = c.post("/secretaria/vendedor/whatsapp", json={"celular": "999000111", "texto": "alta X"}).json()
    assert "no está registrado" in r["respuesta"]
    r = c.post("/secretaria/vendedor/whatsapp", json={"celular": "955111222",
                                                       "texto": "alta Ana Ríos, médica, 911 222 333, DNI 12345678"}).json()
    assert "ha leído y aceptado" in r["respuesta"] and not c.get("/simulador/estado").json()["clientes"]
    r = c.post("/secretaria/vendedor/whatsapp", json={"celular": "955111222", "texto": "Sí"}).json()
    assert "doctora Ana Ríos" in r["respuesta"]
    e = c.get("/simulador/estado").json()
    assert e["clientes"][0]["vendedor"] == "MDP01" and e["clientes"][0]["plan"] == "por_pagar"
    # Héctor 25-dic: primero paga su mes; la bienvenida le llega recién al activarla (test_activacion.py)
    assert not any("¡Bienvenida" in m["texto"] for m in e["chats"]["911222333"])
    r = c.post("/secretaria/vendedor/whatsapp", json={"celular": "955111222", "texto": "alta Ana Ríos, 911222333, 12345678"})
    assert "ya tiene Secretaria VIP" in r.json()["respuesta"]
    r = c.post("/secretaria/vendedor/whatsapp", json={"celular": "955111222", "texto": "alta Beto Paz, 922333444, 12345678"})
    r = c.post("/secretaria/vendedor/whatsapp", json={"celular": "955111222", "texto": "sí"})
    assert "ya está registrado" in r.json()["respuesta"]
    assert "Listo para cobrar" in c.post("/secretaria/vendedor/whatsapp",
                                         json={"celular": "955111222", "texto": "mi cuenta"}).json()["respuesta"]


def test_ordenes_sin_ia_por_whatsapp():
    from fastapi.testclient import TestClient
    from secretaria import simulador
    simulador._qr_de_ejemplo()
    c = TestClient(simulador.crear_app())
    c.post("/secretaria/fichas", json={"acepto_terminos": True, "cliente_id": "a", "negocio": "x", "nombre": "Carlos Concha", "rubro": "abogado",
                                       "tratamiento": "doctor", "movil": "911111111", "dni": "11111111", "plan": "prueba"})
    r = c.post("/secretaria/whatsapp", json={"cliente_id": "a", "texto": "Si me llama Carmen Suárez dile que la "
                                             "sentencia sale el jueves; yo la llamo el viernes a las 10"}).json()
    assert "Recado para Carmen Suárez" in r["respuesta"] and "a las 10" in r["respuesta"]
    r = c.post("/secretaria/whatsapp", json={"cliente_id": "a", "texto": "pase directo a mi esposa Luisa Pérez 987654321"})
    assert "Luisa Pérez" in r.json()["respuesta"]
    g = c.post("/simulador/llamada", json={"cliente_id": "a", "numero": "987654321", "segundos": 30}).json()["guion"]
    assert "Pase directo" in g[0]
    g = c.post("/simulador/llamada", json={"cliente_id": "a", "numero": "944", "nombre": "Carmen Suárez",
                                           "segundos": 40}).json()["guion"]
    assert any("la sentencia sale el jueves" in x for x in g)


def test_aviso_yape_como_en_dark_kitchen():
    """Notification Forwarder del celular de cobro: filtra lo que no es abono, saca nombre y código, no duplica."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from secretaria import yape
    from secretaria.api import crear_router

    a = yape.leer_aviso("Yape! Juan C. Guevara R. te envió un pago por S/ 75.90. El cód. de seguridad es: 482",
                        LUNES_8AM)
    assert a.monto == 75.90 and a.nombre == "Juan C. Guevara R" and a.codigo == "482"
    b = yape.leer_aviso("Recibiste S/ 34.90 de Ana Ríos por Plin", LUNES_8AM)
    assert b.monto == 34.90 and b.nombre.startswith("Ana Ríos")
    for no in ("Rosa te pide S/ 20.00", "Yapeaste a Pedro S/ 10.00", "Promo: gana S/ 500 en el sorteo"):
        assert yape.leer_aviso(no, LUNES_8AM) is None
    # el código de seguridad manda sobre el nombre
    cap = yape.Yapeo(75.90, "Otra Persona Cualquiera", fecha=LUNES_8AM, origen="captura", codigo="482")
    assert yape.calza(cap, a) and not yape.calza(yape.Yapeo(75.90, "Juan Guevara", fecha=LUNES_8AM,
                                                            origen="captura", codigo="111"), a)

    lib = LibretaMemoria([])
    app = FastAPI()
    app.include_router(crear_router({"libreta": lib}, lambda t: None, lambda: None))
    cli = TestClient(app)
    cuerpo = {"title": "Yape", "text": "Juan Guevara te envió un pago por S/ 59.90", "package": "com.bcp.innovacxion.yapeapp",
              "timestamp_ms": 1765800000000}
    assert cli.post("/secretaria/yape/aviso?k=x", json=cuerpo).json()["monto"] == 59.90
    assert cli.post("/secretaria/yape/aviso?k=x", json=cuerpo).json().get("repetido")       # reenviado 2 veces
    assert cli.post("/secretaria/yape/aviso", json={"text": "Te pide S/ 5.00"}).json().get("ignorado")
    assert len(lib.yapeos) == 1


def test_simulador_llamada_con_voz_turno_a_turno():
    """Héctor 15-dic 16:12: la llamada entrante se prueba hablando, como en la realidad."""
    from fastapi.testclient import TestClient
    from secretaria import llamada_simulada as ls, simulador
    assert ls.leer_nombre("Hola, buenas tardes, soy carmen suárez") == "Carmen Suárez"
    assert ls.leer_nombre("me llamo Pedro") == "Pedro" and ls.es_despedida("no, eso es todo, gracias")
    simulador._qr_de_ejemplo()
    c = TestClient(simulador.crear_app())
    c.post("/secretaria/fichas", json={"acepto_terminos": True, "cliente_id": "cli-1", "negocio": "Juan Guevara", "nombre": "Juan Guevara",
                                        "rubro": "abogado", "tratamiento": "doctor", "movil": "987654321", "dni": "41234567",
                                        "plan": "prueba", "configurada": True})
    c.post("/simulador/whatsapp", json={"cliente_id": "cli-1", "texto": "recado para Carmen Suárez: sale el martes"})
    r = c.post("/simulador/conversa", json={"cliente_id": "cli-1", "numero": "944333222"}).json()
    assert "¿Me dice su nombre" in r["nuevo"][-1]["texto"]
    hablar = lambda t: c.post("/simulador/conversa", json={"cliente_id": "cli-1", "id": r["id"], "texto": t}).json()  # noqa: E731
    assert "apellido" in hablar("Soy Carmen")["nuevo"][-1]["texto"]
    assert hablar("Suárez")["nuevo"][-1]["texto"] == "Señora Carmen Suárez, ¿es correcto su nombre?"
    assert "Lo corrijo: su nombre completo es Clara Suárez" in hablar("No, es Clara Suárez")["nuevo"][-1]["texto"]
    assert "Carmen Suárez" in hablar("no, Carmen Suárez")["nuevo"][-1]["texto"]
    dichos = [x["texto"] for x in hablar("sí, correcto")["nuevo"] if x["de"] == "secretaria"]
    assert dichos[0] == "Excelente." and any("sale el martes" in x for x in dichos) and "motivo" in dichos[-1]
    assert "le paso su mensaje" in hablar("Que el doctor me llame por favor")["nuevo"][-1]["texto"]
    fin = hablar("no, nada más, gracias")
    assert fin["terminada"] and fin["nuevo"][-1]["de"] == "sistema"
    e = c.get("/simulador/estado").json()
    assert "944333222" not in e["chats"] and any("Carmen Suárez" in m["texto"] for m in e["chats"]["987654321"])
    # emergencia en cualquier momento
    r = c.post("/simulador/conversa", json={"cliente_id": "cli-1", "numero": "955000111"}).json()
    hablar("Rosa Díaz")
    em = hablar("mi esposo tuvo un accidente, está en el hospital")
    assert not em["terminada"] and any("Le aviso ahora mismo" in x["texto"] for x in em["nuevo"])   # no se pasa
    chat = c.get("/simulador/estado").json()["chats"]["987654321"]
    assert any("EMERGENCIA. Llama: Rosa Díaz, número 955000111" in m["texto"] for m in chat)
    assert any("timbre de emergencia" in m["texto"] for m in chat)
    hablar("no, gracias")
    # el jefe da órdenes por voz
    r = c.post("/simulador/conversa", json={"cliente_id": "cli-1", "numero": "987654321"}).json()
    assert "órdenes" in r["nuevo"][-1]["texto"]
    o = hablar("recado para Luis Pérez: la reunión es el lunes")
    assert "Algo más" in o["nuevo"][-1]["texto"]
    assert hablar("eso es todo")["terminada"]


def test_simulador_oye_el_audio_del_celular(monkeypatch):
    """Héctor 16:19: 'habla pero no me escucha' → el 🎙️ graba y el servidor transcribe (faster-whisper)."""
    from fastapi.testclient import TestClient
    from secretaria import simulador
    monkeypatch.setattr(simulador, "transcribir", lambda audio: "Hola, soy Carmen Suárez")
    c = TestClient(simulador.crear_app())
    r = c.post("/simulador/oir", content=b"\x1aE\xdf\xa3" + b"0" * 500, headers={"content-type": "audio/webm"})
    assert r.json() == {"texto": "Hola, soy Carmen Suárez"}
    assert c.post("/simulador/oir", content=b"").status_code == 413
    pagina = c.get("/simulador")
    assert pagina.headers["permissions-policy"] == "microphone=(self)"


def test_ordenes_por_voz_lee_lo_que_entendio_y_pide_apellido():
    """Héctor 15-dic 17:00: «dile a la señora Juana que venga mañana a las 4» y tiene 2 Juanas → ¿apellido?"""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from secretaria.api import crear_router

    f = ficha(tratamiento="doctor", contactos={"Juana Pérez": "911111111", "Juana Ríos": "922222222",
                                               "María Gómez": "933333333"})
    lib = LibretaMemoria([f])
    app = FastAPI()
    app.include_router(crear_router({"libreta": lib}, lambda t: None, lambda: None))
    c = TestClient(app)
    hablar = lambda t: c.post("/secretaria/ordenes-voz", json={"cliente_id": "abogado-1", "texto": t}).json()  # noqa: E731
    r = hablar("Dile a la señora Juana que venga mañana a las 4 de la tarde")
    assert "¿cuál es el apellido de Juana?" in r["respuesta"] and "Juana Pérez, Juana Ríos" in r["respuesta"]
    r = hablar("Pérez")
    assert "esto es lo que entendí" in r["respuesta"] and "Juana Pérez" in r["respuesta"] and r["segundos"] >= 5
    # una sola María en contactos: se completa sola; "que me llame" = cuando llame, se la paso
    r = hablar("Dile a la señora María que recoja sus pruebas de laboratorio el jueves y que me llame mañana a las 3 de la tarde")
    assert "María Gómez" in r["respuesta"] and "le paso la llamada" in r["respuesta"]
    assert any(p["nombre"] == "María Gómez" and p.get("hasta") for p in lib.fichas["abogado-1"].pase_directo)
    r = hablar("Me va a llamar mi hermana Pepita García")
    assert "Cuando llame Pepita García hoy, le paso la llamada" in r["respuesta"]
    usados = correr(lib.segundos_usados("abogado-1"))
    assert usados > 0                                   # la lectura y la pregunta se descuentan


def test_timbrazo_y_tarjeta_de_ordenes():
    """9 am fuera de la ventana: timbrazo; 60 min sin escribir: segundo; escribe «hola»: le pido su agenda."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from secretaria.api import crear_router
    from secretaria.resumen import revisar

    f = ficha(tratamiento="doctor", configurada=True, movil="977725034")
    lib = LibretaMemoria([f])
    eventos = []

    class Avisos:
        async def enviar(self, evento, datos):
            eventos.append((evento, datos))

    ya = set()
    # Héctor 22:23: llamadas a las 8, 9 y 10 mientras no escriba; solo llamadas, nada de WhatsApp (22:24)
    for minuto in (LUNES_8AM, LUNES_8AM.replace(minute=30), LUNES_8AM.replace(hour=9), LUNES_8AM.replace(hour=10)):
        correr(revisar(lib, Avisos(), minuto, ya))
    timbres = [d for e, d in eventos if e == "secretaria_timbrazo"]
    assert [d["n"] for d in timbres] == [1, 2, 3]
    assert "comuníquese conmigo por WhatsApp diciéndome «hola»" in timbres[0]["si_contesta"]
    assert "coordinar con usted sus actividades del día" in timbres[1]["si_contesta"]
    assert "disculpe que lo moleste" in timbres[2]["si_contesta"]
    assert not [e for e, _ in eventos if e not in ("secretaria_timbrazo",)]   # ni notas de voz ni plantillas
    # si escribió, ya no se le llama
    eventos.clear()
    lib.fichas["abogado-1"].ultimo_mensaje = LUNES_8AM.replace(hour=8, minute=40).isoformat()
    otro = set()
    for minuto in (LUNES_8AM.replace(hour=9), LUNES_8AM.replace(hour=10)):
        correr(revisar(lib, Avisos(), minuto, otro))
    assert not [e for e, _ in eventos if e == "secretaria_timbrazo"]
    assert not [e for e, _ in eventos if e.startswith("secretaria_pregunta")]   # el timbrazo no paga WhatsApp
    # hoy ya timbró dos veces: escribe «hola» → tarjeta + pedido de agenda (gratis: ventana abierta)
    lib.fichas["abogado-1"].timbrazo = datetime.now(LIMA).isoformat()
    app = FastAPI()
    app.include_router(crear_router({"libreta": lib, "avisos": Avisos()}, lambda t: None, lambda: None))
    r = TestClient(app).post("/secretaria/whatsapp", json={"cliente_id": "abogado-1", "texto": "Hola"}).json()
    assert "dígame su agenda de hoy" in r["respuesta"] and eventos[-1][0] == "secretaria_tarjeta_ordenes"
    assert lib.fichas["abogado-1"].ultimo_mensaje


def test_que_le_respondo_y_aviso_por_whatsapp_o_llamada():
    """Héctor 15-dic 22:11–22:15: mensaje con preguntas → «¿qué le respondo?»; su respuesta = recado;
    «por WhatsApp» = UN texto corto desde la empresa (sin audio); «llámala» = la central la llama."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from secretaria import respuestas
    from secretaria.api import crear_router

    f = ficha(tratamiento="doctor", configurada=True, movil="977725034", ultimo_mensaje=datetime.now(LIMA).isoformat())
    lib = LibretaMemoria([f])
    eventos = []

    class Avisos:
        async def enviar(self, evento, datos):
            eventos.append((evento, datos))

    ahora = datetime.now(LIMA)
    assert not correr(respuestas.anotar(lib, Avisos(), f, "María del Carmen García", "955555555",
                                        "Gracias por todo", ahora))           # sin preguntas: no molesta
    assert correr(respuestas.anotar(lib, Avisos(), f, "María del Carmen García", "955555555",
                                    "¿Ya está lista mi receta? ¿A qué hora puedo pasar?", ahora))
    e, d = eventos[-1]
    assert e == "secretaria_que_respondo" and "la señora María del Carmen García" in d["texto"]
    assert "¿Qué le respondo cuando vuelva a llamar?" in d["texto"]
    app = FastAPI()
    app.include_router(crear_router({"libreta": lib, "avisos": Avisos()}, lambda t: None, lambda: None))
    c = TestClient(app)
    wa = lambda t: c.post("/secretaria/whatsapp", json={"cliente_id": "abogado-1", "texto": t}).json()  # noqa: E731
    f.direccion = ""
    r = wa("Dígale que su cita de mañana a las 4 está confirmada, que venga 20 minutos antes")
    assert r["respuesta"] == "Doctor, por favor, indíqueme la dirección donde será la cita."
    r = wa("Avenida Las Margaritas 123, Miraflores")
    e, d = eventos[-1]                     # se le escribe AL TOQUE (Héctor 22:17), sin esperar que llame
    assert e == "secretaria_aviso_whatsapp" and d["numero"] == "955555555" and "voz" not in d
    assert "secretaria virtual del doctor" in d["texto"] and "977 725 034" in d["texto"]
    assert "Por favor, venga 20 minutos antes. Dirección: Avenida Las Margaritas 123, Miraflores." in d["texto"]
    assert "responda" not in d["texto"].lower() and "Ya le escribí" in r["respuesta"]
    assert [x.texto for x in correr(lib.recados("abogado-1")) if x.para_nombre == "María del Carmen García"]
    assert not lib.fichas["abogado-1"].por_responder
    # arquitecto en su oficina: la dirección sale de la ficha
    assert respuestas._lugar(ficha(rubro="arquitecto", direccion="Jr. Lampa 456"),
                             "La reunión es mañana a las 2 en mi oficina") == "Jr. Lampa 456"
    assert respuestas._lugar(ficha(rubro="arquitecto", direccion="Jr. Lampa 456"), "La reunión es mañana a las 2") is None
    # otra pregunta, ahora por voz: «llámalo y dile que…» = la central lo llama
    correr(respuestas.anotar(lib, Avisos(), f, "Juan Ríos", "966666666", "¿Cuándo sale mi sentencia?", ahora))
    hablar = lambda t: c.post("/secretaria/ordenes-voz", json={"cliente_id": "abogado-1", "texto": t}).json()  # noqa: E731
    r = hablar("Llámalo y dile que sale el martes")
    e, d = eventos[-1]
    assert e == "secretaria_devolver_llamada" and "Le llamo de parte del doctor" in d["dice"]
    assert "Me indicó que le comunique: Sale el martes." in d["dice"]
    usados = correr(lib.segundos_usados("abogado-1"))
    assert usados >= respuestas.SEGUNDOS_DEVOLVER + 40              # todo se cobra


def test_cita_por_confirmar_y_secretaria_insiste():
    """Héctor 15-dic 22:20: ella maneja la agenda; si debe consultar, separa la hora, le pregunta al jefe
    (nota de voz con la ventana abierta) y le insiste cada 2 h; al confirmar, WhatsApp a quien llamó."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from secretaria import respuestas
    from secretaria.api import crear_router

    f = ficha(rubro="arquitecto", tratamiento="arquitecto", configurada=True, movil="977725034",
              ultimo_mensaje=LUNES_8AM.isoformat())
    assert f.agendar == "consultar"                                   # por defecto, se le consulta
    lib = LibretaMemoria([f])
    eventos = []

    class Avisos:
        async def enviar(self, evento, datos):
            eventos.append((evento, datos))

    cita, decir = correr(respuestas.pedir_cita(lib, Avisos(), f, "Greco Contratistas", "944000111",
                                               LUNES_8AM.replace(hour=9, minute=30), "ver los planos", LUNES_8AM))
    assert cita and "Se la consulto" in decir and "le aviso por WhatsApp" in decir
    e, d = eventos[-1]
    assert e == "secretaria_confirmar_cita" and "pidió una reunión" in d["texto"] and d["voz"] == d["texto"]
    assert "Motivo: ver los planos" in d["texto"] and "✅ Confírmela" in d["botones"]
    # no contesta: 2 h después, con la ventana abierta, le insiste por nota de voz
    assert not correr(respuestas.insistir(lib, Avisos(), f, LUNES_8AM.replace(hour=8, minute=30)))
    assert correr(respuestas.insistir(lib, Avisos(), f, LUNES_8AM.replace(hour=10)))
    assert "¿Puede confirmármela, por favor, para yo poderle responder?" in eventos[-1][1]["voz"]
    assert not correr(respuestas.insistir(lib, Avisos(), f, LUNES_8AM.replace(hour=11)))   # cada 2 h
    # confirma por WhatsApp → pide la dirección (reunión) → mensaje a Greco
    f.ultimo_mensaje = datetime.now(LIMA).isoformat()
    app = FastAPI()
    app.include_router(crear_router({"libreta": lib, "avisos": Avisos()}, lambda t: None, lambda: None))
    wa = lambda t: TestClient(app).post("/secretaria/whatsapp", json={"cliente_id": "abogado-1", "texto": t}).json()  # noqa: E731
    r = wa("✅ Confírmela")
    assert r["respuesta"] == "Arquitecto, por favor, indíqueme la dirección donde será la reunión."
    wa("Jr. Lampa 456, Cercado")
    e, d = eventos[-1]
    assert e == "secretaria_aviso_whatsapp" and d["numero"] == "944000111"
    assert "Su reunión del lunes 14 a las 9:30 de la mañana está confirmada. Dirección: Jr. Lampa 456, Cercado." in d["texto"]
    assert not lib.fichas["abogado-1"].por_confirmar and len(lib.citas) == 1
    # otra que el jefe rechaza: se borra y pregunta qué decirle
    correr(respuestas.pedir_cita(lib, Avisos(), f, "Ana Ruiz", "955000222", LUNES_8AM.replace(hour=10),
                                 "", LUNES_8AM))
    r = wa("❌ No")
    assert "la cancelo" in r["respuesta"] and len(lib.citas) == 1
    r = wa("Que llame la próxima semana")
    assert eventos[-1][0] == "secretaria_aviso_whatsapp"
    # si dijo «agéndalas sola», queda confirmada de una
    f.agendar = "sola"
    _, decir = correr(respuestas.pedir_cita(lib, Avisos(), f, "Luis Paz", "966000333", LUNES_8AM.replace(hour=10, minute=30),
                                            "", LUNES_8AM))
    assert decir.startswith("Listo, queda agendada") and eventos[-1][0] == "secretaria_cita"


def test_como_vamos_cada_hora_y_media_solo_con_la_ventana_abierta():
    """Héctor 22:26: «Doctor, disculpe que lo interrumpa. ¿Cómo vamos? ¿Tiene nuevas órdenes para mí?»"""
    from secretaria import respuestas
    f = ficha(tratamiento="doctor", configurada=True, ultimo_mensaje=LUNES_8AM.isoformat())
    lib = LibretaMemoria([f])
    eventos = []

    class Avisos:
        async def enviar(self, evento, datos):
            eventos.append((evento, datos))

    t = LUNES_8AM
    assert not correr(respuestas.insistir(lib, Avisos(), f, t.replace(hour=9)))         # escribió hace 1 h
    assert correr(respuestas.insistir(lib, Avisos(), f, t.replace(hour=9, minute=30)))
    e, d = eventos[-1]
    assert e == "secretaria_seguimiento" and d["voz"].startswith(
        "Doctor, disculpe que lo interrumpa. ¿Cómo vamos? ¿Tiene nuevas órdenes para mí?")
    assert "¿me da el cumpleaños de algún familiar o amigo?" in d["voz"]          # de a pocos, una vez al día
    assert not correr(respuestas.insistir(lib, Avisos(), f, t.replace(hour=10, minute=30)))   # cada 1 h 30
    assert correr(respuestas.insistir(lib, Avisos(), f, t.replace(hour=11)))
    assert "cumpleaños" not in eventos[-1][1]["voz"]
    assert not correr(respuestas.insistir(lib, Avisos(), f, t.replace(hour=20, minute=30)))   # de noche no
    f.ordenes_no = t.date().isoformat()
    assert not correr(respuestas.insistir(lib, Avisos(), f, t.replace(hour=13)))              # dijo «no»
    f.ordenes_no, f.ultimo_mensaje = "", (t - timedelta(days=2)).isoformat()
    assert not correr(respuestas.insistir(lib, Avisos(), f, t.replace(hour=14)))              # ventana cerrada


def test_whisper_no_inventa_en_silencio():
    from secretaria.simulador import alucinacion
    assert alucinacion("Llamada a la secretaria de un profesional en Lima, Perú.")
    assert alucinacion("Subtítulos realizados por la comunidad de Amara.org")
    assert not alucinacion("Dile a la señora Juana que venga mañana") and not alucinacion("Sí, gracias, eso es todo")


def test_amigo_por_la_pichanga_y_configuracion_afirmando():
    """Héctor 22:45: no todo es trabajo; la config AFIRMA ("Activo la función…"), otra hora si dice no,
    filtro de bots/vendedores y permiso para enviar mensajes a clientes, amistades y familia."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from secretaria import configuracion, respuestas
    from secretaria import config_simulada as cs
    from secretaria.api import crear_router
    from secretaria.ruteo import Decision, rutear

    f = ficha(rubro="ingeniero", tratamiento="ingeniero", nombre="Luis Soto", profesional="el ingeniero Luis Soto",
              configurada=True, movil="977725034", ultimo_mensaje=datetime.now(LIMA).isoformat())
    lib = LibretaMemoria([f])
    eventos = []

    class Avisos:
        async def enviar(self, evento, datos):
            eventos.append((evento, datos))

    ahora = datetime.now(LIMA)
    assert correr(respuestas.anotar(lib, Avisos(), f, "Juan Carlos Ríos", "955111222",
                                    "Oye Luis, ¿te apuntas a la pichanga de mañana?", ahora))
    assert "por un asunto personal" in eventos[-1][1]["texto"] and "«dile que sí»" in eventos[-1][1]["texto"]
    app = FastAPI()
    app.include_router(crear_router({"libreta": lib, "avisos": Avisos()}, lambda t: None, lambda: None))
    wa = lambda t: TestClient(app).post("/secretaria/whatsapp", json={"cliente_id": "abogado-1", "texto": t}).json()  # noqa: E731
    wa("Dile que sí")
    e, d = eventos[-1]
    assert e == "secretaria_aviso_whatsapp" and d["texto"].endswith("Dice que sí.") and "consulta" not in d["texto"]
    correr(respuestas.anotar(lib, Avisos(), f, "Juan Carlos Ríos", "955111222", "¿Vienes al cumpleaños?", ahora))
    r = wa("Dile que me llame")
    assert "Él le pide que lo llame." in eventos[-1][1]["texto"] and "le paso la llamada directo" in r["respuesta"]
    assert any(p["nombre"] == "Juan Carlos Ríos" and p["hasta"] for p in lib.fichas["abogado-1"].pase_directo)
    # sin permiso para enviar mensajes: queda como recado
    f.habilidades["enviar_mensajes"] = False
    n = len(eventos)
    correr(respuestas.anotar(lib, Avisos(), f, "Ana Paz", "955333444", "¿Puede revisar mis planos?", ahora))
    assert "función de enviarle mensajes está apagada" in wa("Que el viernes")["respuesta"]
    assert not [x for x, _ in eventos[n:] if x == "secretaria_aviso_whatsapp"]
    # configuración: afirma, y si no quiere la agenda a las 9 se le ofrece otra hora
    g = ficha(rubro="medico")
    guia = configuracion.instrucciones_configuracion(g)
    assert "puedo bloquear las llamadas de bots de cobranza" in guia and "bancos y financieras" in guia
    assert "compañías de seguros" in guia and "recordatoria viva: conmigo va a hablar más que con su esposa" in guia
    assert "responderle de inmediato por WhatsApp" in guia and not g.activa("responder_al_toque")
    assert "horario laboral (de 8 AM a 6 PM)" in guia and "control total" in guia and "confidencialidad" in guia
    c = cs.Conversacion()
    c.paso, c.i = "habilidad", [h.clave for h in configuracion.PASO3].index("agenda_manana")
    cs.responder(c, g, "a las 7")
    assert g.hora_agenda == "07:00" and g.activa("agenda_manana") and "7 de la mañana" in c.dialogo[-2]["texto"]
    cs.responder(c, g, "a las 11 de la noche")
    assert g.hora_resumen == "23:00"
    # filtro apagado: el vendedor lo atiende la secretaria (no se cuelga)
    g.habilidades["filtro"] = False
    assert rutear(Decision("colgar", "marcador", spam=True), g, None).accion == "secretaria"
    g.habilidades["filtro"] = True
    assert rutear(Decision("colgar", "marcador", spam=True), g, None).accion == "colgar"


def test_pagos_cumpleanos_empresas_y_calendario(monkeypatch):
    """Héctor 22:49–22:53: bancos no se cortan (3 llamadas → ¿qué les digo?), pagos de cada mes (un día antes),
    cumpleaños, y todo en un calendario."""
    from datetime import date
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from secretaria import calendario, config_simulada as cs, configuracion, pagos_mes, respuestas
    from secretaria.api import crear_router
    from secretaria.modelos import LlamadaDia

    f = ficha(tratamiento="doctor", configurada=True, movil="977725034", ultimo_mensaje=datetime.now(LIMA).isoformat())
    lib = LibretaMemoria([f])
    eventos = []

    class Avisos:
        async def enviar(self, evento, datos):
            eventos.append((evento, datos))

    ahora = datetime.now(LIMA)
    for _ in range(3):
        correr(lib.registrar_llamada(LlamadaDia("abogado-1", ahora, "014000000", "secretaria", nombre="Carla",
                                                detalle="de BBVA, mensaje: pago de su tarjeta de crédito")))
    assert pagos_mes.empresa_de("Carla del BBVA") == "BBVA"
    assert correr(respuestas.anotar(lib, Avisos(), f, "Carla del BBVA", "014000000",
                                    "Llamamos por el pago de su tarjeta de crédito", ahora))
    assert "he recibido 3 llamadas de BBVA por el tema de sus tarjetas de crédito" in eventos[-1][1]["texto"]
    app = FastAPI()
    app.include_router(crear_router({"libreta": lib, "avisos": Avisos()}, lambda t: None, lambda: None))
    wa = lambda t: TestClient(app).post("/secretaria/whatsapp", json={"cliente_id": "abogado-1", "texto": t}).json()  # noqa: E731
    r = wa("Dile que yo pago todos los meses el 14")
    assert "Cuando llame BBVA, les diré" in r["respuesta"]
    assert "¿Desea que le recuerde el día 13 de cada mes que tiene que pagar su tarjeta de crédito BBVA" in r["respuesta"]
    r = wa("Sí, hazme recordar")
    assert "El 13 de cada mes: pagar su tarjeta de crédito BBVA" in r["respuesta"]
    assert f.respuestas_empresa["BBVA"].startswith("Yo pago")
    # orden directa y cumpleaños
    assert "El 11 de cada mes" in wa("Recuérdame el 11 de cada mes pasar la pensión de mis hijos")["respuesta"]
    assert "Cumpleaños de su mamá: 3 de mayo" in wa("El cumpleaños de mi mamá es el 3 de mayo")["respuesta"]
    # en la agenda: pago "solo" el mismo día; pagos de la config un día antes; cumpleaños un día antes y el día
    configuracion.anotar_pago(f, 15, "pagar el internet")
    assert pagos_mes.lineas_de_hoy(f.pagos_mes, date(2027, 1, 14)) == ["💳 Mañana 15 toca pagar el internet."]
    assert pagos_mes.lineas_de_hoy(f.pagos_mes, date(2027, 1, 11)) == ["💳 Hoy toca pasar la pensión de sus hijos."]
    from secretaria import cumpleanos
    assert cumpleanos.lineas_de_hoy(f.cumpleanos, date(2027, 5, 2)) == ["🎂 Mañana es el cumpleaños de su mamá."]
    # configuración de recordatorios (guion 16-dic): ahora o de a pocos → triaje → bloques
    from secretaria import recordatorios
    g = ficha(rubro="medico")
    c = cs.Conversacion()
    c.paso = "pagos_modo"
    cs.responder(c, g, "ahora")
    assert "vehículo propio" in c.dialogo[-1]["texto"]
    for t in ("sí", "no", "no"):
        cs.responder(c, g, t)
    assert c.dialogo[-1]["texto"].startswith("Hablemos de su casa")
    cs.responder(c, g, "la luz el 18, el agua el 20, el gas no tengo y el internet no me acuerdo")
    assert "la luz, el 18 de cada mes" in c.dialogo[-2]["texto"] and "pensión de alimentos?" in c.dialogo[-1]["texto"]
    cs.responder(c, g, "el gimnasio el 5")             # de otro bloque: igual se anota
    assert any(p.get("clave") == "gimnasio" for p in g.pagos_mes) and "internet" in g.pagos_sin_fecha
    cs.responder(c, g, "el SOAT vence el 3 de marzo")  # anual
    assert {"clave": "soat", "dia": 3, "texto": recordatorios.POR_CLAVE["soat"].hacer, "cada": 12, "mes": 3} in g.pagos_mes
    assert recordatorios.lineas_de_hoy(g.pagos_mes, date(2027, 3, 2))[0].startswith("💳 Mañana 3 de marzo toca")
    assert "Me falta la fecha de: " in recordatorios.falta_fecha(g)
    assert recordatorios.completar_fecha(g, "el internet lo pago el 8") and "internet" not in g.pagos_sin_fecha
    # de a pocos: un bloque cada mañana; la respuesta por WhatsApp lo anota
    h = ficha(rubro="medico", modo_recordatorios="pocos", bloques_pendientes=["casa", "salud"])
    assert "Hablemos de su casa" in recordatorios.pregunta_de_hoy(h, date(2027, 1, 4))
    assert "Mañana seguimos" in recordatorios.responder_bloque(h, "la luz el 12")
    # cambios al instante (Héctor 04:08): «cambia la regla de los bancos», «borra el recordatorio del gimnasio»
    from secretaria import cambios
    assert "bancos y financieras" in cambios.responder(g, "Cambia la regla de los bancos", date(2027, 1, 4))
    assert "Listo: las corto." in cambios.responder(g, "córtalas", date(2027, 1, 4)) and not g.activa("bancos")
    assert "Listo: les pregunto" in cambios.responder(g, "cambia la regla de los bancos: que les preguntes el motivo",
                                                      date(2027, 1, 4))
    assert "borré" in cambios.responder(g, "Borra el recordatorio del gimnasio", date(2027, 1, 4))
    assert not any(p.get("clave") == "gimnasio" for p in g.pagos_mes) and "gimnasio" in g.recordatorios_no_aplica
    assert cambios.responder(g, "borra el recado de Carmen", date(2027, 1, 4)) is None
    assert "de 9 de la mañana a 7 de la noche" in cambios.responder(g, "cambia mi horario de 9 a 7", date(2027, 1, 4))
    cambios.responder(g, "Estoy de vacaciones hasta el 15 de enero", date(2027, 1, 4))
    assert g.vacaciones_hasta == "2027-01-15" and g.no_disponible(datetime(2027, 1, 10, 11, tzinfo=LIMA)) == "vacaciones"
    assert g.no_disponible(datetime(2027, 1, 16, 11, tzinfo=LIMA)) == ""
    assert g.no_disponible(datetime(2027, 1, 16, 20, tzinfo=LIMA)) == "fuera_de_horario"
    assert "Bienvenid" in cambios.responder(g, "ya volví", date(2027, 1, 12)) and not g.vacaciones_hasta
    ics_g = calendario.armar(g, [], [], date(2027, 1, 4))
    assert "DTSTART;VALUE=DATE:20270303" in ics_g and "RRULE:FREQ=YEARLY" in ics_g     # SOAT: una vez al año
    # calendario .ics con clave
    url = calendario.enlace("https://x.pe", "abogado-1", "")
    assert "/secretaria/calendario/abogado-1.ics?k=" in url
    cliente = TestClient(app)
    assert cliente.get("/secretaria/calendario/abogado-1.ics?k=mala").status_code == 404
    from app.config import config
    monkeypatch.setattr(config, "api_token", "clave-de-prueba")     # sin ella no se abre ningún calendario
    ics = cliente.get("/secretaria/calendario/abogado-1.ics?k=" + calendario.clave("abogado-1", config.api_token)).text
    assert "BEGIN:VCALENDAR" in ics and "RRULE:FREQ=MONTHLY;BYMONTHDAY=13" in ics and "RRULE:FREQ=YEARLY" in ics
    assert "Cumpleaños de su mamá" in ics and all(len(x.encode()) <= 75 for x in ics.split("\r\n"))
    assert "calendario" in wa("calendario")["respuesta"]


def test_recomendar_a_un_amigo_que_se_registra_solo():
    """Héctor 23:37–23:45: el cliente comparte su enlace; el amigo se registra solo (sin vendedor). Nada de minutos:
    se le PROMETE su súper beso (o rosa) virtual y le llega al día siguiente, solo por texto. El mensaje para
    reenviar va con la imagen «Recomiéndame»."""
    from fastapi.testclient import TestClient
    from secretaria import referidos, simulador
    simulador._qr_de_ejemplo()
    c = TestClient(simulador.crear_app())
    c.post("/secretaria/fichas", json={"acepto_terminos": True, "cliente_id": "cli-987654321", "negocio": "Juan Guevara", "nombre": "Juan Guevara",
                                       "rubro": "ingeniero", "tratamiento": "ingeniero", "movil": "987654321",
                                       "dni": "41234567", "plan": "prueba"})
    c.post("/simulador/whatsapp", json={"cliente_id": "cli-987654321", "texto": "recomendar"})
    e = c.get("/simulador/estado").json()
    aviso, msg = e["chats"]["987654321"][-2]["texto"], e["chats"]["987654321"][-1]["texto"]
    assert "mañana le envío su súper beso virtual" in aviso and "minutos" not in aviso
    assert "wa.me/51900000000" in msg and "beso" not in msg and e["chats"]["987654321"][-1]["imagen"]
    from urllib.parse import unquote
    pedido = unquote(msg.split("text=")[1].split()[0])
    cod = referidos.leer_codigo(pedido)
    assert cod and "Me recomendó Juan Guevara" in pedido
    hablar = lambda t: c.post("/simulador/vendedor/whatsapp", json={"celular": "966000111", "texto": t})  # noqa: E731
    hablar(pedido)
    assert "escríbame su nombre y apellido" in c.get("/simulador/estado").json()["chats"]["966000111"][-1]["texto"]
    hablar("María Rosa Díaz, ingeniero, 41234599")
    e = c.get("/simulador/estado").json()
    assert "los acepta?" in e["chats"]["966000111"][-1]["texto"] and len(e["clientes"]) == 1
    hablar("Sí, acepto")
    e = c.get("/simulador/estado").json()
    assert "Listo, Ingeniera María Rosa Díaz" in e["chats"]["966000111"][-1]["texto"] or \
        "Listo, ingeniera María Rosa Díaz" in e["chats"]["966000111"][-1]["texto"]
    nueva = next(x for x in e["clientes"] if x["id"] == "cli-966000111")
    assert nueva
    lib = c.app.state.secretaria["libreta"] if hasattr(c.app.state, "secretaria") else None
    if lib:
        f = correr(lib.ficha("cli-966000111"))
        assert f.referido_por == "cli-987654321" and not f.vendedor and f.genero == "f"
        juan = correr(lib.ficha("cli-987654321"))
        assert juan.regalo_pendiente.get("amigo")
    assert referidos.es_social("Pichanga con la promo a las 8") and not referidos.es_social("Llamar a Pedro Ruiz")


def test_regalo_por_recomendar_llega_al_dia_siguiente_por_texto():
    from secretaria import referidos, resumen
    from secretaria.libreta import LibretaMemoria
    class Av:
        def __init__(self):
            self.eventos = []

        async def enviar(self, evento, datos):
            self.eventos.append((evento, datos))
    lib, av = LibretaMemoria(), Av()
    f = Ficha(cliente_id="c-r", negocio="Ana Ruiz", profesional="la señora Ana Ruiz", nombre="Ana Ruiz", genero="f", movil="988777666", plan="vip_75")
    hoy = datetime(2026, 12, 16, 9, 0, tzinfo=LIMA)
    f.regalo_pendiente = {"dia": "2026-12-17", "amigo": "Rosa Díaz"}
    correr(lib.guardar_ficha(f))
    correr(resumen.revisar(lib, av, hoy, set()))
    assert not [e for e in av.eventos if e[0] == "secretaria_regalo"]       # todavía no: es una promesa
    correr(resumen.revisar(lib, av, hoy + timedelta(days=1), set()))
    r = [e for e in av.eventos if e[0] == "secretaria_regalo"]
    assert r and "súper rosa virtual" in r[0][1]["texto"] and "imagen" not in r[0][1]
    assert "súper rosa virtual" in referidos.promesa(f)


def test_asistente_hombre_o_mujer():
    """Héctor 23:41: el cliente elige si su asistente es mujer u hombre (voz y textos en concordancia)."""
    from secretaria import asistente, config_simulada as cs, referidos, tratamiento
    f = Ficha(cliente_id="c-a", negocio="Pedro Pérez", profesional="el señor Pedro Pérez", plan="vip_75")
    c = cs.empezar(f)
    for t in ("Pedro Pérez", "sí"):
        cs.responder(c, f, t)
    assert "voz masculina o voz femenina" in c.dialogo[-1]["texto"]
    cs.responder(c, f, "hombre, porque mi esposa es celosa")
    assert f.asistente == "m" and "su secretario" in c.dialogo[-1]["texto"] and "Carlos" in c.dialogo[-1]["texto"]
    cs.responder(c, f, "ponle Martín")
    assert f.nombre_asistente == "Martín" and "decir «Secretario»" in c.dialogo[-1]["texto"]
    assert "profesión libre" in c.dialogo[-1]["texto"]
    assert asistente.voz_gemini(f) != asistente.voz_gemini(Ficha(cliente_id="x", negocio="x", profesional="x"))
    f.profesional = "el ingeniero Pedro Pérez"
    assert "soy Martín, el asistente virtual del ingeniero" in tratamiento.saludo(f)
    assert "mis amigos secretarios virtuales" in referidos.promesa(f) and "abrazo" in referidos.promesa(f)
    assert asistente.leer("mujer") == "f" and asistente.leer("que sea varón") == "m" and asistente.leer("no sé") is None
    from secretaria.prompts import instrucciones
    p = instrucciones(f)
    assert "Eres el secretario virtual" in p and "Eres un asistente virtual" in p


def test_imagen_recomiendame_y_enlace_corto():
    from secretaria import referidos
    from secretaria.tarjeta_yape import tarjeta_recomiendame
    assert tarjeta_recomiendame()[:4] == b"\x89PNG"
    f = Ficha(cliente_id="c-z", negocio="Juan Guevara", profesional="Juan Guevara", nombre="Juan Guevara")
    corto = referidos.enlace_corto(f, "https://aduana.paenchanchar.com/")
    assert corto == "https://aduana.paenchanchar.com/secretaria/r/" + referidos.codigo(f)
    assert "Me recomendó Juan" in __import__("urllib.parse").parse.unquote(referidos.destino(referidos.codigo(f), "Juan", "900000000"))
    assert "referrer=ref%3D" in referidos.destino("RABCDE", "", "", "https://play.google.com/store/apps/details?id=x")
    html = referidos.pagina_corta("https://wa.me/1", "https://x/img.png")
    assert 'og:image" content="https://x/img.png"' in html and "refresh" in html
    assert "asistente virtual" in referidos.mensaje_para_compartir(f, "900000000", "https://a.b")


def test_fuera_de_horario_va_al_buzon_y_toma_el_recado():
    """Héctor 16-dic 04:08–04:09: 8 AM a 6 PM; fuera de horario o de vacaciones → buzón que toma el recado y lo
    agenda igual; las emergencias siguen (timbre + WhatsApp)."""
    from fastapi.testclient import TestClient
    from secretaria import simulador
    simulador._qr_de_ejemplo()
    c = TestClient(simulador.crear_app())
    c.post("/secretaria/fichas", json={"acepto_terminos": True, "cliente_id": "h", "negocio": "x", "nombre": "Carlos Concha", "rubro": "abogado",
                                       "tratamiento": "doctor", "movil": "911111111", "dni": "11111112", "plan": "prueba"})
    g = c.post("/simulador/llamada", json={"cliente_id": "h", "numero": "944", "nombre": "Carmen Suárez", "hora": "20:00",
                                           "mensaje": "que me llame mañana"}).json()["guion"]
    assert "FUERA DE HORARIO" in g[0] and "no está disponible" in g[1] and any("Recado anotado" in x for x in g)
    g = c.post("/simulador/llamada", json={"cliente_id": "h", "numero": "945", "nombre": "Rosa Díaz", "hora": "21:00",
                                           "mensaje": "a mi hijo lo llevaron al hospital"}).json()["guion"]
    assert any("EMERGENCIA" in x for x in g)
    g = c.post("/simulador/llamada", json={"cliente_id": "h", "numero": "944", "nombre": "Carmen Suárez", "hora": "10:00",
                                           "mensaje": "hola"}).json()["guion"]
    assert not any("BUZÓN" in x for x in g)
    r = c.post("/secretaria/whatsapp", json={"cliente_id": "h", "texto": "Estoy de vacaciones"}).json()
    assert "Que descanse" in r["respuesta"]
    g = c.post("/simulador/llamada", json={"cliente_id": "h", "numero": "944", "nombre": "Carmen Suárez", "hora": "10:00",
                                           "mensaje": "hola"}).json()["guion"]
    assert "DE VACACIONES" in g[0]
    assert "Bienvenido" in c.post("/secretaria/whatsapp", json={"cliente_id": "h", "texto": "ya volví"}).json()["respuesta"]
    r = c.post("/secretaria/whatsapp", json={"cliente_id": "h", "texto": "cambia la regla de los seguros"}).json()
    assert "compañías de seguros" in r["respuesta"]
    r = c.post("/secretaria/whatsapp", json={"cliente_id": "h", "texto": "no"}).json()
    assert "Listo" in r["respuesta"]


def test_correcciones_de_la_prueba_de_hector(monkeypatch):
    """16-dic 04:36: «clave requerida», consulta de llamadas, QR con «pagar» y estado de clientes del vendedor."""
    from fastapi.testclient import TestClient
    from secretaria import simulador
    monkeypatch.setenv("SIMULADOR_CLAVE", "clave-de-prueba")
    simulador._qr_de_ejemplo()
    app = simulador.crear_app()
    import base64
    c = TestClient(app, headers={"authorization": "Basic " + base64.b64encode(b"x:clave-de-prueba").decode()})
    assert TestClient(app).get("/simulador/estado").status_code == 401
    c.post("/secretaria/vendedores", json={"codigo": "VEN01", "nombre": "Pilar Rojas", "celular": "955000111"})
    c.post("/secretaria/fichas", json={"acepto_terminos": True, "cliente_id": "q", "negocio": "x", "nombre": "Carlos Concha", "rubro": "abogado",
                                       "tratamiento": "doctor", "movil": "911000222", "dni": "11111113", "plan": "prueba",
                                       "vendedor": "VEN01"})
    c.post("/simulador/llamada", json={"cliente_id": "q", "numero": "944", "nombre": "Ernesto García",
                                       "mensaje": "que me llame"})
    c.post("/simulador/whatsapp", json={"cliente_id": "q", "texto": "Quiero que me des un resumen de las llamadas "
                                        "de hoy y si tengo alguna llamada del señor Ernesto García"})
    chat = [m["texto"] for m in c.get("/simulador/estado").json()["chats"]["911000222"]]
    assert any("Sí, Ernesto García llamó" in t for t in chat) and not any("Clave requerida" in t for t in chat)
    c.post("/simulador/whatsapp", json={"cliente_id": "q", "texto": "pagar"})
    c.post("/simulador/whatsapp", json={"cliente_id": "q", "texto": "plan 75"})
    e = c.get("/simulador/estado").json()
    assert any("¿Qué plan desea?" in m["texto"] for m in e["chats"]["911000222"])
    assert any(m.get("imagen") for m in e["chats"]["911000222"])          # llegó la tarjeta con el QR
    v = e["vendedores"][0]["sus_clientes"][0]
    assert v["debe"] == 125.90 and "Concha" in v["cliente"]


def test_se_equivoco_vuelve_a_la_pregunta_anterior():
    """Héctor 16-dic 04:44: entendió mal su especialidad → «se equivocó» la vuelve a preguntar y la corrige."""
    from secretaria import config_simulada as cs
    f = Ficha(cliente_id="e", negocio="Ana Ríos", profesional="Ana Ríos", rubro="ingeniero")
    c = cs.empezar(f)
    assert "se equivocó" in c.dialogo[0]["texto"]
    for t in ("Ana", "Ríos", "sí", "femenina", "que se llame Laura", "soy ingeniero", "civil"):
        cs.responder(c, f, t)
    assert f.especialidad == "civil"
    cs.responder(c, f, "se equivocó")
    assert c.dialogo[-1]["texto"].startswith("Disculpe, lo corrijo. ¿Cuál es su especialidad?") and f.especialidad == ""
    cs.responder(c, f, "de sistemas")
    assert f.especialidad == "de sistemas" and c.paso == "trato"
    cs.responder(c, f, "me equivoqué")                 # la frase que usará Héctor
    assert c.dialogo[-1]["texto"].startswith("Disculpe, lo corrijo. ¿Cuál es su especialidad?")


def test_nombre_de_la_secretaria_y_activacion():
    """Héctor 18/19-dic: el cliente le pone nombre a su secretaria; la app la despierta con «Secretaria + nombre»."""
    from secretaria import asistente
    assert asistente.leer_nombre("que se llame Laura") == "Laura"
    assert asistente.leer_nombre("ponle maría josé") == "María José"
    assert asistente.leer_nombre("Carmen") == "Carmen"
    assert asistente.leer_nombre("no sé qué nombre ponerle a mi secretaria todavía") is None
    assert asistente.leer_nombre("") is None
    f = Ficha(cliente_id="n", negocio="x", profesional="x")
    assert asistente.activacion(f) == {"palabra": "secretaria", "nombre": "", "frase": "secretaria"}
    asistente.poner_nombre(f, "Laura")
    assert asistente.activacion(f)["frase"] == "secretaria Laura"
    f.asistente = "m"
    asistente.poner_nombre(f, "Carlos")
    assert asistente.activacion(f)["frase"] == "secretario Carlos"
    from secretaria.configuracion import instrucciones_configuracion
    assert "nombre_asistente" in instrucciones_configuracion(f)
