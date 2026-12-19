"""Leer fotos de recetas, facturas y citaciones por WhatsApp (Héctor 19-dic-2026)."""

import asyncio
from datetime import date, datetime

from secretaria import configuracion, documentos
from secretaria.documentos import Documento
from secretaria.libreta import LIMA, LibretaMemoria
from secretaria.modelos import Ficha

AHORA = datetime(2026, 12, 19, 9, 0, tzinfo=LIMA)   # sábado
HOY = AHORA.date()


def ficha(**kw):
    base = dict(cliente_id="doc-1", negocio="Consultorio", profesional="el doctor Pérez", nombre="Juan Pérez",
                movil="987654321", plan="vip_59")
    return Ficha(**{**base, **kw})


def correr(c):
    return asyncio.run(c)


FACTURA = {"tipo": "factura", "emisor": "Luz del Sur", "asunto": "recibo de luz", "monto": "145,30",
           "vence": "2026-12-28"}
CITACION = {"tipo": "citacion", "emisor": "Juzgado de Paz de Surco", "asunto": "audiencia de conciliación",
            "fecha": "2026-12-22", "hora": "10:30"}
RECETA = {"tipo": "receta", "emisor": "Dra. Ramos", "medicamentos": [
    {"nombre": "Amoxicilina", "dosis": "500 mg", "frecuencia": "cada 8 horas", "duracion": "7 días"}],
    "fecha": "2027-01-05"}


def test_apagada_por_defecto_y_en_el_guion():
    f = ficha()
    assert not f.activa("leer_documentos")
    h = configuracion.POR_CLAVE["leer_documentos"]
    texto = configuracion.oferta(h, f)
    assert texto.startswith("Activo la función para leer las fotos") and texto.endswith("¿Está de acuerdo?")
    assert "leer_documentos" in [x.clave for x in configuracion.PASO3]
    assert configuracion.responder(f, "leer_documentos", "sí, claro") and f.activa("leer_documentos")


def test_de_dict_limpia_lo_que_llega():
    d = Documento.de_dict({"tipo": "FACTURA", "monto": "1.234,5x", "vence": "28/12", "hora": "9.30 am",
                           "medicamentos": [{"nombre": ""}, "basura"]})
    assert d.tipo == "factura" and d.monto == 0 and d.vence == "" and d.hora == "09:30" and d.medicamentos == []
    assert Documento.de_dict({"tipo": "carta"}).tipo == "otro"


def test_propuesta_factura_recuerda_un_dia_antes():
    d = Documento.de_dict(FACTURA)
    t = documentos.propuesta(d, HOY)
    assert "S/145,30" in t and "lunes 28 de diciembre" in t and "domingo 27 de diciembre, un día antes" in t
    assert "¿Está bien?" in t and "todos los meses" in t
    o = documentos.a_ordenes(d, HOY)
    assert len(o) == 1 and o[0].tipo == "hacer" and o[0].fecha == "2026-12-27" and "Luz del Sur" in o[0].texto


def test_factura_vencida_y_sin_fecha():
    d = Documento.de_dict({**FACTURA, "vence": "2026-12-10"})
    assert "Ya está vencido" in documentos.propuesta(d, HOY)
    assert documentos.a_ordenes(d, HOY)[0].fecha == HOY.isoformat()
    d = Documento.de_dict({**FACTURA, "vence": ""})
    assert documentos.propuesta(d, HOY).endswith("¿Para qué fecha es el pago?")


def test_citacion_pide_direccion_y_receta_sin_detalle_en_calendario():
    d = Documento.de_dict(CITACION)
    t = documentos.propuesta(d, HOY)
    assert "martes 22 de diciembre a las 10:30 de la mañana" in t and t.endswith("¿En qué dirección es?")
    r = Documento.de_dict(RECETA)
    t = documentos.propuesta(r, HOY)
    assert "Amoxicilina 500 mg cada 8 horas 7 días" in t and "Control: martes 5 de enero" in t
    o = documentos.a_ordenes(r, HOY)
    assert [x.tipo for x in o] == ["hacer", "ir"] and all(x.texto.startswith("💊") for x in o)

    from secretaria import calendario
    from secretaria.modelos import Tarea
    ics = calendario.armar(ficha(), [], [Tarea("doc-1", o[0].texto, HOY, tipo="hacer")], HOY)
    assert "Amoxicilina" not in ics and "Medicamentos (detalle en su WhatsApp)" in ics


def test_conversacion_completa_factura_con_mensual():
    lib, f, estado = LibretaMemoria([ficha()]), ficha(), {}
    documentos.guardar_pendiente(estado, f.cliente_id, AHORA, Documento.de_dict(FACTURA))
    r = correr(documentos.responder(lib, None, f, "es de todos los meses", AHORA, estado))
    assert "Y todos los meses" in r["respuesta"]
    r = correr(documentos.responder(lib, None, f, "sí", AHORA, estado))
    assert r["respuesta"].startswith("✅ Guardado") and "cada mes, el 28" in r["respuesta"]
    assert f.pagos_mes == [{"dia": 28, "texto": "pagar recibo de luz de Luz del Sur"}]
    tareas = correr(lib.tareas_entre("doc-1", HOY, date(2027, 1, 31)))
    assert len(tareas) == 1 and tareas[0].fecha == date(2026, 12, 27)
    assert correr(documentos.responder(lib, None, f, "sí", AHORA, estado)) is None   # ya no espera nada


def test_citacion_direccion_y_correccion_de_monto():
    lib, f, estado = LibretaMemoria([ficha()]), ficha(), {}
    documentos.guardar_pendiente(estado, f.cliente_id, AHORA, Documento.de_dict(CITACION))
    r = correr(documentos.responder(lib, None, f, "sí", AHORA, estado))
    assert r["respuesta"] == "¿En qué dirección es?"       # «sí» no basta: falta la dirección
    r = correr(documentos.responder(lib, None, f, "Es en Av. Benavides 1555, Surco", AHORA, estado))
    assert "en Av. Benavides 1555, Surco" in r["respuesta"] and "¿Está bien?" in r["respuesta"]
    r = correr(documentos.responder(lib, None, f, "ok", AHORA, estado))
    assert "Benavides" in r["respuesta"] and "Le aviso por WhatsApp" in r["respuesta"]

    documentos.guardar_pendiente(estado, f.cliente_id, AHORA, Documento.de_dict(FACTURA))
    r = correr(documentos.responder(lib, None, f, "el monto es 150", AHORA, estado))
    assert "S/150,00" in r["respuesta"]
    r = correr(documentos.responder(lib, None, f, "no", AHORA, estado))
    assert r["respuesta"] == "Listo, no guardé nada de esa foto."


def test_oferta_si_activa_y_vence_en_24_horas():
    from datetime import timedelta
    lib, f, estado = LibretaMemoria([ficha()]), ficha(), {}
    documentos.guardar_pendiente(estado, f.cliente_id, AHORA)
    r = correr(documentos.responder(lib, None, f, "sí", AHORA, estado))
    assert r["respuesta"] == documentos.ACTIVADA and f.activa("leer_documentos")
    documentos.guardar_pendiente(estado, f.cliente_id, AHORA, Documento.de_dict(FACTURA))
    assert correr(documentos.responder(lib, None, f, "sí", AHORA + timedelta(hours=25), estado)) is None
    assert documentos.activar_por_texto(f, "apaga leer fotos") and not f.activa("leer_documentos")
    assert documentos.activar_por_texto(f, "Activa la función para leer documentos") and f.activa("leer_documentos")


def test_endpoint_documento(monkeypatch):
    from fastapi.testclient import TestClient

    from app import main
    from app.config import config
    from secretaria import yape

    monkeypatch.setattr(config, "api_token", "secreto")
    monkeypatch.setattr(config, "google_api_key", "x")
    lib = LibretaMemoria([ficha()])
    main.estado["libreta"] = lib
    vistos = []

    async def falso_leer(api_key, imagen, mime, modelo, hoy, lector=""):
        vistos.append(len(imagen))
        return Documento.de_dict(FACTURA)

    async def no_es_yape(*a, **k):
        return None

    monkeypatch.setattr(documentos, "leer", falso_leer)
    monkeypatch.setattr(yape, "leer_captura", no_es_yape)
    h = {"X-Token": "secreto", "Content-Type": "image/jpeg"}
    try:
        cli = TestClient(main.api)
        # apagada: no la lee, le ofrece activarla
        r = cli.post("/secretaria/documento?celular=987654321", content=b"foto", headers=h)
        assert r.json()["respuesta"] == documentos.OFERTA and not vistos
        r = cli.post("/secretaria/whatsapp", json={"cliente_id": "doc-1", "texto": "sí"}, headers={"X-Token": "secreto"})
        assert r.json()["respuesta"] == documentos.ACTIVADA
        # activada: la lee, pregunta, y con el «sí» la guarda; se descuentan 10 s
        r = cli.post("/secretaria/documento?celular=987654321", content=b"foto", headers=h)
        assert "Luz del Sur" in r.json()["respuesta"] and r.json()["segundos"] == 10 and vistos == [4]
        r = cli.post("/secretaria/whatsapp", json={"cliente_id": "doc-1", "texto": "sí"}, headers={"X-Token": "secreto"})
        assert r.json()["respuesta"].startswith("✅ Guardado")
        # celular desconocido / no es imagen
        r = cli.post("/secretaria/documento?celular=999000111", content=b"foto", headers=h)
        assert "No encuentro su celular" in r.json()["respuesta"]
        assert cli.post("/secretaria/documento?celular=987654321", content=b"x",
                        headers={**h, "Content-Type": "application/pdf"}).status_code == 415
    finally:
        main.estado["libreta"] = None
