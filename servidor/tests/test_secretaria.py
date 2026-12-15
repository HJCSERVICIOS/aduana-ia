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
                horario={"lun": ["09:00-11:00"], "mar": ["09:00-10:00"]}, minutos_por_cita=30, plan="vip_49")
    return Ficha(**{**base, **kw})


def correr(coro):
    return asyncio.run(coro)


# ---------- recados ----------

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
    f, lib = ficha(plan="vip_49"), LibretaMemoria([ficha()])

    async def flujo():
        assert (await minutos.saldo(lib, f)).plan_s == 90 * 60
        _, aviso = await minutos.registrar(lib, f, 10)  # menos de 15 s: gratis
        assert not aviso and (await minutos.saldo(lib, f)).usados_s == 0
        _, aviso = await minutos.registrar(lib, f, 72 * 60)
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

    lib = LibretaMemoria([ficha(cliente_id=config.titular_id)])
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
        assert "90" in r.json()["respuesta"]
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
