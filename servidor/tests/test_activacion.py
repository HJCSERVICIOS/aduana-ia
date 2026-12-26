"""Demo del vendedor → pago → código de activación → 7 días de prueba → desafiliarse (Héctor 25-dic)."""

import asyncio
import re
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from secretaria import activacion, comisiones, minutos
from secretaria.demo_viva import Demos
from secretaria.libreta import LIMA, LibretaMemoria
from secretaria.paciente_whatsapp import codigo, elegir_hora, recordar_citas
from secretaria.vendedor_app import clave_correcta

CEL = "987654321"


class Buzon:
    def __init__(self):
        self.todo = []

    async def enviar(self, evento, datos):
        self.todo.append((evento, datos))

    def de(self, evento):
        return [d for e, d in self.todo if e == evento]


@pytest.fixture
def m():
    """La API completa (secretaria + vendedor + app) con libreta en memoria y un vendedor con su clave."""
    from secretaria import api, api_app, app_activacion, vendedor_app
    lib, buzon = LibretaMemoria(), Buzon()
    estado = {"libreta": lib, "avisos": buzon}
    app = FastAPI()
    app.include_router(api.crear_router(estado, lambda t: None, lambda r: None))
    app.include_router(vendedor_app.crear_router(estado))
    app.include_router(api_app.crear_router(estado))
    app.include_router(app_activacion.crear_router(estado))
    c = TestClient(app)
    x = SimpleNamespace(lib=lib, buzon=buzon, c=c, estado=estado)
    x.clave = c.post("/secretaria/vendedores", json={"codigo": "MDP01", "nombre": "María Ruiz",
                                                     "celular": "955111222"}).json()["clave"]
    x.llave = c.post("/vender/entrar", json={"codigo": "mdp01", "clave": x.clave}).json()["llave"]
    x.h = {"X-Llave": x.llave}
    return x


def registrar(m, cel=CEL, dni="41234567", nombre="carlos concha", h=None):
    return m.c.post("/vender/clientes", headers=h or m.h, json={
        "nombre": nombre, "profesion": "Médico", "celular": cel, "dni": dni, "plan": "vip_59", "acepto": True})


def pagar(m, operacion="111", monto=109.90, plan="vip_59", cel=CEL):
    r = m.c.post("/secretaria/pagos", json={"cliente_id": "cli-" + cel, "monto": monto, "plan": plan,
                                            "operacion": operacion})
    assert r.status_code == 200, r.text
    return m.buzon.de("secretaria_codigo_activacion")[-1]["codigo"]


def activar(m, codigo, cel=CEL):
    return m.c.post("/app/activar", json={"celular": cel, "codigo": codigo, "equipo": "Samsung",
                                             "acepto": True})


def ficha(m, cel=CEL):
    return m.lib.fichas["cli-" + cel]


# ---------------- pagar, activar ----------------

def test_recorrido_registra_paga_activa(m):
    r = registrar(m).json()
    assert r["fase"] == "por_pagar" and r["por_cobrar"] == 109.90
    assert not m.buzon.de("secretaria_bienvenida")
    codigo = pagar(m)
    assert re.fullmatch(r"[A-Z2-9]{4}-[A-Z2-9]{4}", codigo)
    f = ficha(m)
    assert activacion.por_pagar(f) and codigo.replace("-", "") not in str(f.por_activar)    # solo su huella
    assert not m.lib.movimientos                       # la comisión nace al activar
    # el vendedor sabe que pagó, pero no recibe ni ve el código
    assert codigo not in str(m.buzon.de("secretaria_vendedor_pago"))
    lista = m.c.get("/vender/clientes", headers=m.h).json()
    assert lista[0]["fase"] == "por_activar" and codigo not in str(lista)

    r = activar(m, codigo.lower())
    assert r.status_code == 200 and r.json()["estado"]["fase"] == "garantia" and r.json()["estado"]["dias_prueba"] == 7
    assert ficha(m).plan == "vip_59" and m.buzon.de("secretaria_bienvenida")
    hoy = datetime.now(LIMA).date()
    assert ficha(m).pagado_hasta == (hoy + timedelta(days=37)).isoformat()      # 7 de prueba + sus 30
    assert activar(m, codigo).status_code == 401                                # un solo uso
    yo = m.c.get("/app/yo", headers={"Authorization": "Bearer " + r.json()["llave"]}).json()
    assert yo["estado"]["fase"] == "garantia" and "59,90" in yo["estado"]["si_se_va"]


def test_sin_pagar_no_hay_codigo_ni_secretaria(m):
    registrar(m)
    assert m.c.post(f"/vender/clientes/cli-{CEL}/codigo", headers=m.h).status_code == 409
    assert activar(m, "ABCD-EFG2").status_code == 401
    from app.portero import Decision
    from secretaria.ruteo import rutear
    assert rutear(Decision("ia", "persona"), ficha(m), None, "911").accion == "buzon"      # sin IA


def test_codigo_ajeno_equivocado_y_reemplazado(m):
    registrar(m)
    viejo = pagar(m)
    registrar(m, "911222333", "11112222", "ana ríos")
    de_ana = pagar(m, "222", cel="911222333")
    assert activar(m, de_ana).status_code == 401                 # el de otra persona no sirve
    assert m.c.post(f"/vender/clientes/cli-{CEL}/codigo", headers=m.h).status_code == 200
    nuevo = m.buzon.de("secretaria_codigo_activacion")[-1]["codigo"]
    assert activar(m, viejo).status_code == 401 and activar(m, nuevo).status_code == 200


def test_cinco_intentos_y_se_bloquea(m):
    registrar(m)
    codigo = pagar(m)
    for _ in range(5):
        assert activar(m, "ZZZZ-ZZZ9").status_code == 401
    assert activar(m, codigo).status_code == 429


def test_una_captura_sin_el_yape_real_no_activa(m, monkeypatch):
    """El vendedor sube una captura inventada: sin el aviso de Yape en el celular de la empresa, no pasa nada."""
    from secretaria import api
    from secretaria.yape import Yapeo
    registrar(m)

    async def leer(*a, **k):
        return Yapeo(109.90, "Carlos Concha", CEL, "777", datetime.now(LIMA), "captura")
    monkeypatch.setattr(api.yape, "leer_captura", leer)
    monkeypatch.setattr(api.config, "google_api_key", "x")
    r = m.c.post(f"/vender/clientes/cli-{CEL}/captura", headers={**m.h, "content-type": "image/png"}, content=b"png")
    assert r.status_code == 200 and r.json()["fase"] == "por_pagar"
    assert not m.buzon.de("secretaria_codigo_activacion")


def test_activa_por_whatsapp(m):
    registrar(m)
    codigo = pagar(m)
    decir = lambda t: m.c.post("/secretaria/whatsapp", json={"cliente_id": "cli-" + CEL, "texto": t}).json()["respuesta"]
    assert "código de activación" in decir("hola")
    assert "Activada" in decir(f"mi código es {codigo}")
    assert ficha(m).plan == "vip_59"


# ---------------- desafiliarse ----------------

def test_se_desafilia_en_la_app_y_se_le_devuelve(m):
    registrar(m)
    llave = activar(m, pagar(m)).json()["llave"]
    assert m.lib.movimientos
    h = {"Authorization": "Bearer " + llave}
    assert m.c.post("/app/desafiliar", json={}, headers=h).status_code == 400          # falta confirmar
    assert m.c.post("/app/desafiliar", json={"confirmo": True}).status_code == 401     # sin sesión
    r = m.c.post("/app/desafiliar", json={"confirmo": True, "motivo": "no me gustó"}, headers=h).json()
    assert r["devolucion"] == 59.90 and "##004#" in r["texto"]
    assert activacion.por_pagar(ficha(m)) and not m.lib.movimientos           # sin venta no hay comisión
    assert "DEVOLVERLE" in m.buzon.de("secretaria_baja")[0]["texto"]
    m.c.post("/app/desafiliar", json={"confirmo": True}, headers=h)           # dos toques: no se devuelve dos veces
    deuda = m.c.get("/secretaria/devoluciones").json()
    assert len(deuda) == 1 and deuda[0]["monto"] == 59.90 and deuda[0]["motivo"] == "no me gustó"
    assert m.c.post(f"/secretaria/devoluciones/cli-{CEL}/hecha?operacion=9").json()["monto"] == 59.90
    assert m.c.get("/secretaria/devoluciones").json() == []
    assert m.c.post(f"/secretaria/devoluciones/cli-{CEL}/hecha").status_code == 409
    assert m.c.post("/app/orden", json={"texto": "hola"}, headers=h).status_code == 403


def test_pago_y_no_activo_tambien_recupera_su_dinero(m):
    registrar(m)
    codigo = pagar(m)
    decir = lambda t: m.c.post("/secretaria/whatsapp", json={"cliente_id": "cli-" + CEL, "texto": t}).json()["respuesta"]
    assert "devolvemos" in decir("desafiliarme") and not ficha(m).desafiliacion    # primero pregunta
    assert "59,90" in decir("sí, desafiliarme")
    assert activar(m, codigo).status_code == 401


def correr(x):
    return asyncio.run(x)


def test_despues_de_los_siete_dias_no_devuelve_y_atiende_hasta_el_final(m):
    registrar(m)
    activar(m, pagar(m))
    f, ahora = ficha(m), datetime.now(LIMA)
    assert activacion.por_devolver(f, ahora + timedelta(days=6, hours=23)) == 59.90
    dia8 = ahora + timedelta(days=7, minutes=1)
    r = correr(activacion.desafiliar(m.lib, m.buzon, f, dia8))
    assert r["devolucion"] == 0 and r["hasta"] == f.pagado_hasta and f.plan == "vip_59" and m.lib.movimientos
    assert not correr(activacion.cerrar_si_termino(m.lib, m.buzon, f, ahora + timedelta(days=37)))
    assert correr(activacion.cerrar_si_termino(m.lib, m.buzon, f, ahora + timedelta(days=38)))
    assert activacion.por_pagar(f)


def test_la_garantia_se_da_una_sola_vez(m):
    registrar(m)
    activar(m, pagar(m))
    f = ficha(m)
    correr(activacion.desafiliar(m.lib, m.buzon, f, datetime.now(LIMA)))
    r = activar(m, pagar(m, "333"))
    assert r.json()["estado"]["fase"] == "activo" and activacion.por_devolver(ficha(m), datetime.now(LIMA)) == 0
    assert activacion.devolucion_pendiente(ficha(m)) == 59.90      # la primera se le sigue debiendo


def test_bono_del_vendedor_recien_el_dia_ocho(m):
    registrar(m)
    activar(m, pagar(m))
    hoy = datetime.now(LIMA).date()
    bono = lambda d: [x for x in comisiones.por_pagar(m.lib.movimientos, hoy + timedelta(days=d)) if x.tipo == "bono"]
    assert not bono(7) and len(bono(8)) == 1


def test_se_paga_el_15_y_el_30():
    for desde, paga in (("2027-01-13", "2027-01-15"), ("2027-01-15", "2027-01-15"), ("2027-01-16", "2027-01-30"),
                        ("2027-01-31", "2027-02-15"), ("2027-02-26", "2027-02-28"), ("2028-02-16", "2028-02-29"),
                        ("2026-12-31", "2027-01-15"), ("2027-04-30", "2027-04-30")):
        assert comisiones.dia_de_pago(date.fromisoformat(desde)).isoformat() == paga


def test_al_vendedor_se_le_paga_solo_por_los_que_siguen_suscritos(m):
    """Canceló después de los 7 días y antes del día de pago: esa comisión se retiene; si vuelve, se paga."""
    from secretaria.resumen import por_pagar_a_vendedores
    registrar(m)
    activar(m, pagar(m))
    f, luego = ficha(m), datetime.now(LIMA) + timedelta(days=10)
    assert "S/40,00" in correr(por_pagar_a_vendedores(m.lib, luego.date()))
    correr(activacion.desafiliar(m.lib, m.buzon, f, luego))
    assert correr(por_pagar_a_vendedores(m.lib, luego.date())) == ""
    assert correr(m.lib.marcar_comisiones_pagadas("MDP01", luego.date())) == (0, 0)
    assert m.c.get("/secretaria/vendedores/MDP01/cuenta").json()["retenido"] == 40
    f.desafiliacion = {}         # volvió a pagar (pagos.py)
    assert correr(m.lib.marcar_comisiones_pagadas("MDP01", luego.date())) == (1, 40.0)


def test_el_aviso_a_la_empresa_sale_solo_en_dia_de_pago(m):
    from secretaria.resumen import revisar
    registrar(m)
    activar(m, pagar(m))
    m.lib.movimientos[0].pagar_desde = date(2027, 1, 13)
    for dia in (14, 15, 18):       # el 18 es lunes: ya no se paga los lunes
        correr(revisar(m.lib, m.buzon, datetime(2027, 1, dia, 9, 0, tzinfo=LIMA), set()))
        assert len(m.buzon.de("secretaria_vendedores_por_pagar")) == (0 if dia == 14 else 1)


def test_primer_pago_lleva_la_inscripcion_y_solo_se_devuelve_el_mes(m):
    """S/129,90 → S/40 al vendedor desde el día 8; si se arrepiente, S/79,90 de vuelta y la caja cuadra."""
    registrar(m)
    r = m.c.post(f"/vender/clientes/cli-{CEL}/cobro", json={"plan": "vip_79"}, headers=m.h).json()
    assert r["por_cobrar"] == 129.90 and r["inscripcion"] == 50
    pedido = m.buzon.de("secretaria_cobro")[-1]["texto"]
    assert "S/129,90 (S/79,90 de su primer mes + S/50,00 de activación asistida, un pago único)" in pedido
    assert "le devolvemos S/79,90 de su mes (la activación asistida de S/50 no se devuelve)" in pedido
    corto = m.c.post("/secretaria/pagos", json={"cliente_id": "cli-" + CEL, "monto": 79.90, "plan": "vip_79"})
    assert corto.status_code == 400 and "129,90" in corto.json()["detail"]         # sin la activación asistida no activa
    activar(m, pagar(m, monto=129.90, plan="vip_79"))
    assert [(x.tipo, x.monto, x.pago_neto) for x in m.lib.movimientos] == [("bono", 40.0, 42.37)]
    assert "S/79,90" in activacion.pregunta(ficha(m), datetime.now(LIMA))
    d = correr(activacion.desafiliar(m.lib, m.buzon, ficha(m), datetime.now(LIMA)))
    assert d["devolucion"] == 79.90 and not m.lib.movimientos and "79,90" in m.buzon.de("secretaria_baja")[-1]["texto"]
    assert m.c.post(f"/secretaria/devoluciones/cli-{CEL}/hecha?operacion=9").json()["monto"] == 79.90
    assert round(sum(p[2] for p in m.lib.pagos), 2) == 50.0 == sum(p[5] for p in m.lib.pagos)   # queda la activación asistida
    # vuelve: no paga otra activación asistida, y como ahora se queda, el vendedor gana su venta una sola vez
    r = m.c.post(f"/vender/clientes/cli-{CEL}/cobro", json={"plan": "vip_79"}, headers=m.h).json()
    assert r["por_cobrar"] == 79.90 and r["inscripcion"] == 0
    assert m.c.get("/vender/clientes", headers=m.h).json()[0]["fase"] == "por_pagar"
    activar(m, pagar(m, "222", 79.90, "vip_79"))
    assert [(x.tipo, x.monto) for x in m.lib.movimientos] == [("bono", 40.0)]
    m.c.post("/secretaria/pagos", json={"cliente_id": "cli-" + CEL, "monto": 79.90, "plan": "vip_79", "operacion": "333"})
    m.c.post("/secretaria/pagos", json={"cliente_id": "cli-" + CEL, "monto": 34.90, "recarga": "30", "operacion": "334"})
    assert [(x.tipo, x.monto) for x in m.lib.movimientos] == [("bono", 40.0), ("residual", 5.0)]   # renueva; la recarga no paga


def test_se_arrepiente_antes_de_activar_y_vuelve(m):
    registrar(m)
    pagar(m, monto=129.90, plan="vip_79")
    ahora = datetime.now(LIMA)
    assert correr(activacion.desafiliar(m.lib, m.buzon, ficha(m), ahora))["devolucion"] == 79.90
    activar(m, pagar(m, "222", 79.90, "vip_79"))
    assert activacion.por_devolver(ficha(m), ahora) == 79.90 and [x.monto for x in m.lib.movimientos] == [40.0]


def test_yape_de_129_90_se_cruza_solo_sin_cobro_previo(m):
    from secretaria import yape
    registrar(m)
    f = ficha(m)
    assert yape.que_pago(f, 129.90) == ("plan", "vip_79") and yape.que_pago(f, 79.90) is None
    f.inscripcion = "2026-12-25"
    assert yape.que_pago(f, 79.90) == ("plan", "vip_79") and yape.que_pago(f, 129.90) is None


def test_los_minutos_del_plan_son_uno_solo_para_los_37_dias(m):
    registrar(m)
    activar(m, pagar(m))
    f = ficha(m)
    assert minutos.periodo(f, datetime.now(LIMA)) == minutos.periodo(f, datetime.now(LIMA) + timedelta(days=36))


# ---------------- el vendedor ----------------

def test_clave_del_vendedor(m):
    v = m.lib.vendedores["MDP01"]
    assert m.clave not in v.clave_huella and clave_correcta(v, m.clave.lower()) and not clave_correcta(v, "")
    assert not clave_correcta(None, "x")
    assert m.c.get("/vender/yo").status_code == 401
    for _ in range(4):
        assert m.c.post("/vender/entrar", json={"codigo": "MDP01", "clave": "mala"}).status_code == 401
    assert m.c.post("/vender/entrar", json={"codigo": "MDP01", "clave": m.clave}).status_code == 429


def test_un_vendedor_no_ve_los_clientes_de_otro(m):
    registrar(m)
    clave = m.c.post("/secretaria/vendedores", json={"codigo": "JP02", "nombre": "Juan Paz",
                                                     "celular": "955000111"}).json()["clave"]
    h = {"X-Llave": m.c.post("/vender/entrar", json={"codigo": "JP02", "clave": clave}).json()["llave"]}
    assert m.c.get("/vender/clientes", headers=h).json() == []
    for ruta in ("codigo", "cobro"):
        assert m.c.post(f"/vender/clientes/cli-{CEL}/{ruta}", json={"plan": "vip_59"}, headers=h).status_code == 404
    demo = m.c.post("/vender/demo", headers=m.h, json={"nombre": "Ana Ríos"}).json()["id"]
    assert m.c.get(f"/vender/demo/{demo}", headers=h).status_code == 410


def test_aplicativo_del_vendedor_se_instala(m):
    r = m.c.get("/vender")
    assert "manifest.json" in r.text and "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert m.c.get("/vender/manifest.json").json()["display"] == "standalone"
    assert m.c.get("/vender/icono.png").content[:4] == b"\x89PNG"


# ---------------- la demostración en vivo ----------------

def test_demo_contesta_con_su_nombre_y_le_llega_el_whatsapp(m):
    d = m.c.post("/vender/demo", headers=m.h, json={"nombre": "carlos concha", "profesion": "Médico"}).json()
    assert d["numero"] == ""                       # sin número contratado no ofrece llamar de verdad
    post = lambda que, **k: m.c.post(f"/vender/demo/{d['id']}/{que}", headers=m.h, json=k).json()
    assert "del doctor Carlos Concha" in post("llamar")["dicho"][0]["texto"]
    assert "nombre" in post("decir", texto="Hola, quiero una cita")["dicho"][-1]["texto"]
    post("decir", texto="Soy Carmen Suárez")
    assert "¿Cuál le conviene?" in post("decir", texto="sí")["dicho"][-1]["texto"]
    r = post("decir", texto="la primera")
    assert "¿Se la confirmo?" in r["chat"][-1]["texto"]
    r = post("decir", texto="no, gracias")
    assert r["terminada"] and "Carmen Suárez" in r["chat"][-1]["texto"] and "cita" in r["chat"][-1]["texto"]
    assert m.c.post(f"/vender/demo/{d['id']}/decir", headers=m.h, json={"texto": "hola"}).status_code == 409
    # por WhatsApp le deja un recado, y se lo da a esa persona cuando llama
    assert "Rosa Díaz" in post("chat", texto="Si llama Rosa Díaz, dile que la espero el martes a las 4")["chat"][-1]["texto"]
    post("llamar")
    post("decir", texto="Rosa Díaz")
    assert any("martes a las 4" in x["texto"] for x in post("decir", texto="sí")["dicho"])
    # nada de esto existe para la empresa
    assert not m.lib.fichas and not m.lib.llamadas and not m.buzon.de("secretaria_demo")


def test_demo_llamada_de_verdad_solo_desde_el_celular_anotado(m):
    demos = Demos()
    d = demos.crear("V", nombre="Ana Ríos", rubro="abogado", tratamiento="doctora", genero="f", celular=CEL)
    assert demos.entra_llamada("911000000", m.buzon) == ""
    correr(d.avisos.enviar("secretaria_resumen", {"nombre": "x"}))
    assert not m.buzon.de("secretaria_demo")               # todavía no llamó: a ese celular no se le escribe
    assert [bool(demos.entra_llamada(CEL, m.buzon)) for _ in range(4)] == [True, True, True, False]
    correr(d.avisos.enviar("secretaria_resumen", {"nombre": "Juan Paz", "mensajes": [{"mensaje": "llámeme"}]}))
    e = m.buzon.de("secretaria_demo")[0]
    assert e["celular"] == CEL and "Juan Paz" in e["texto"] and "llámeme" in e["texto"]
    assert "secretaria virtual" in correr(demos.entra_whatsapp(CEL, "¿quién eres?", m.buzon))
    assert correr(demos.entra_whatsapp("911000000", "hola", m.buzon)) is None
    d.vence = datetime.now(LIMA)
    assert demos.entra_llamada(CEL, m.buzon) == "" and demos.de_vendedor(d.id, "V") is None


def test_portero_manda_la_llamada_a_la_demo(monkeypatch):
    from app import main
    from secretaria.demo_viva import demos
    monkeypatch.setitem(main.estado, "libreta", LibretaMemoria())
    monkeypatch.setitem(main.estado, "avisos", Buzon())
    monkeypatch.setattr(main.config, "secretaria_ranuras", 1)
    d = demos.crear("P", nombre="Ana Ríos", rubro="abogado", tratamiento="doctora", genero="f", celular=CEL)
    c = TestClient(main.api)
    assert c.get("/portero", params={"numero": CEL, "hablo": 1, "ms": 900}).text == "secretaria/" + d.ficha.cliente_id
    assert not c.get("/portero", params={"numero": "911000000", "hablo": 1, "ms": 900}).text.startswith("secretaria/demo")


def test_elegir_hora():
    a, b = datetime(2026, 12, 28, 10, 0), datetime(2026, 12, 28, 15, 0)
    for texto, sale in (("la primera", a), ("la segunda por favor", b), ("a las tres", b), ("a las 10", a), ("1", a), ("2", b), ("10:00", a), ("3:00 pm", b), ("10:30", None), ("sí", a),
                        ("mejor el jueves", None), ("a las 5", None), ("ninguna", None), ("el lunes", None)):
        assert elegir_hora(texto, [a, b]) == sale, texto


def test_guion_el_paciente_escribe_y_saca_su_cita(m):
    d = m.c.post("/vender/demo", headers=m.h, json={"nombre": "carlos concha", "profesion": "Médico"}).json()
    post = lambda t: m.c.post(f"/vender/demo/{d['id']}/paciente", headers=m.h, json={"texto": t}).json()
    r = post("Doctor, necesito cita para mañana")["paciente"][-1]["texto"]
    assert "Laura, la asistente virtual del doctor Carlos Concha" in r and "1️⃣ Cardiología" in r
    r = post("1")["paciente"][-1]["texto"]
    assert "10:30 de la mañana" in r and "4 de la tarde" in r
    r = post("10:30")
    assert "Cita confirmada" in r["paciente"][-1]["texto"] and "1 hora antes" in r["paciente"][-1]["texto"]
    assert "*Juan García* sacó cita" in r["chat"][-1]["texto"]          # y el doctor se entera al instante


def test_paciente_de_verdad_con_el_enlace_de_su_doctor(m):
    registrar(m)
    activar(m, pagar(m))
    f = ficha(m)
    escribe = lambda t: m.c.post("/secretaria/nuevo/whatsapp", json={"celular": "944555666", "texto": t}).json()["respuesta"]
    assert "Para registrarlo" in escribe("Doctor, necesito cita")       # sin enlace no se sabe con quién
    assert "Cardiología" in escribe(f"Hola, quiero una cita con el doctor ({codigo(f)})")
    assert "¿Qué día y a qué hora" in escribe("2")                      # no puso su horario: no se inventa
    escribe("gracias")
    f.horario = {x: ["09:00-13:00", "15:00-18:00"] for x in ("lun", "mar", "mie", "jue", "vie", "sab", "dom")}
    escribe(codigo(f))
    escribe("2")
    assert "nombre" in escribe("1")
    r = escribe("Juan García")
    assert "Se la consulto al doctor" in r and "confirmada" not in r     # él pidió que le consulten
    cita = m.lib.citas[-1]
    antes, enviados = cita.inicio - timedelta(minutes=60), set()
    recordados = lambda: [x for x in m.buzon.de("secretaria_aviso_whatsapp") if "le recuerdo" in x["texto"]]
    correr(recordar_citas(m.lib, m.buzon, f, antes, enviados))
    assert not recordados()                                              # todavía sin confirmar
    f.por_confirmar = []
    for _ in range(2):
        correr(recordar_citas(m.lib, m.buzon, f, antes, enviados))
    assert len(recordados()) == 1 and recordados()[0]["numero"] == "944555666"


def test_si_llama_alguien_no_es_un_si_a_la_cita():
    from secretaria.respuestas import _SI_CITA
    assert _SI_CITA.match("si") and _SI_CITA.match("si, confirmela") and _SI_CITA.match("confirmela")
    assert not _SI_CITA.match("si llama rosa diaz, dile que venga") and not _SI_CITA.match("si me llama juan")
