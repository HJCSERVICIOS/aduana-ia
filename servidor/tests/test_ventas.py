"""Venta de Aduana: sin pago no hay código, el código es del cliente, y los 7 días devuelven el mes."""

import asyncio
import re
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main
from app.planes import AlmacenPlanes
from app.portero import LIMA
from app.ventas import ACTIVACION_ASISTIDA, AlmacenVentas, AlmacenVentasSupabase, VentaInvalida, Ventas, nuevo_codigo, ventas

LLAVE = {"X-Token-Planes": "llave-de-hector"}
CEL = "987654321"


class Avisos:
    def __init__(self):
        self.dichos = []

    async def enviar(self, evento, datos):
        self.dichos.append((evento, datos["celular"], datos["texto"]))


@pytest.fixture
def cli(monkeypatch):
    monkeypatch.setattr(main.config, "planes_token", "llave-de-hector")
    monkeypatch.setattr(main.config, "api_token", "token-central")
    monkeypatch.setattr(main.config, "yape_token", "token-yape")
    monkeypatch.setattr(main.config, "telefono_titular", "")
    monkeypatch.setattr(main.config, "numero_aduana", "014567890")
    monkeypatch.setattr(main.planes, "almacen", AlmacenPlanes())
    monkeypatch.setattr(ventas, "almacen", AlmacenVentas())
    ventas.intentos.fallos.clear()
    monkeypatch.setitem(main.estado, "avisos", Avisos())
    monkeypatch.setattr(main.correlador, "telefonos", {})
    monkeypatch.setattr(main.correlador, "_avisos", [])
    c = TestClient(main.api)
    r = c.post("/ventas/vendedores", headers=LLAVE, json={"codigo": "maria01", "nombre": "María", "clave": "secreta1"})
    assert r.json()["codigo"] == "MARIA01" and "clave" not in r.json()
    return c


def sesion(c, codigo="MARIA01", clave="secreta1"):
    return {"X-Sesion": c.post("/ventas/entrar", json={"codigo": codigo, "clave": clave}).json()["sesion"]}


def vender(c, s, cel=CEL, plan="plus"):
    r = c.post("/ventas", headers=s, json={"nombre": "Ana Ríos", "celular": cel, "plan": plan, "acepta": True})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def pagar(c, vid, op="OP-000001", monto=49.90):
    return c.post(f"/ventas/{vid}/pago", headers=LLAVE, json={"operacion": op, "monto": monto})


def activar(c, codigo, cel=CEL):
    return c.post("/activar", json={"celular": cel, "codigo": codigo})


def adelantar(dias):
    """Corre los relojes guardados hacia atrás, como si hubieran pasado los días."""
    for c in ventas.almacen.datos["cuentas"].values():
        c["garantia_hasta"] = (datetime.fromisoformat(c["garantia_hasta"]) - timedelta(days=dias)).isoformat()


def test_de_la_demo_a_la_devolucion(cli):
    s = sesion(cli)
    vid = vender(cli, s)
    assert cli.get("/ventas/mias", headers=s).json()["ventas"][0]["estado"] == "por_pagar"
    codigo = pagar(cli, vid).json()["codigo"]
    assert re.fullmatch(r"[A-HJKMNP-Z2-9]{4}-[A-HJKMNP-Z2-9]{4}", codigo) and re.search(r"\d", codigo)
    evento, cel, texto = main.estado["avisos"].dichos[-1]
    assert (evento, cel) == ("aduana_codigo", CEL) and codigo in texto
    assert codigo not in cli.get("/ventas/mias", headers=s).text          # el vendedor no lo ve
    assert codigo not in str(ventas.almacen.datos)                        # ni queda guardado en claro

    r = activar(cli, codigo.lower().replace("-", " ")).json()
    assert r["numero_aduana"] == "014567890" and r["plan"]["plan"] == "plus" and r["plan"]["garantia_hasta"]
    dias = datetime.fromisoformat(r["plan"]["vence"]) - datetime.now(LIMA)
    assert timedelta(days=36, hours=23) < dias <= timedelta(days=37)      # 7 de prueba + 30 pagados
    assert activar(cli, codigo).status_code == 401                        # sirve una sola vez
    assert main.correlador.telefonos == {CEL: "cli-" + CEL}

    t = {"X-Token": r["token"]}
    p = cli.get("/plan", headers=t).json()
    assert p["troleadas_quedan"] == 30 and p["regalo_hoy"] is True
    e = cli.post("/plan/desafiliar", headers=t).json()
    assert (e["plan"], e["devolucion"], e["renueva"]) == ("", 29.90, False)   # el mes, no la activación asistida
    texto = main.estado["avisos"].dichos[-1][2]
    assert "S/ 29,90 de tu mes" in texto.replace(".", ",") and "activación asistida no se devuelve" in texto
    assert asyncio.run(main.planes.troleo("cli-" + CEL)) == "colgar"
    assert cli.get("/ventas/panel", headers=LLAVE).json()["ventas"][0]["estado"] == "devolucion"
    r = cli.post(f"/ventas/{vid}/devuelta", headers=LLAVE, json={"operacion": "DEV-0001"})
    assert r.json()["estado"] == "devuelta"
    assert cli.post(f"/ventas/{vid}/devuelta", headers=LLAVE, json={"operacion": "DEV-0002"}).status_code == 400


def test_la_garantia_es_una_vez_por_persona(cli):
    s = sesion(cli)
    t = {"X-Token": activar(cli, pagar(cli, vender(cli, s)).json()["codigo"]).json()["token"]}
    cli.post("/plan/desafiliar", headers=t)
    r = activar(cli, pagar(cli, vender(cli, s), "OP-000002").json()["codigo"]).json()
    assert r["plan"]["garantia_hasta"] == "" and r["plan"]["regalo_hoy"] is False
    assert datetime.fromisoformat(r["plan"]["vence"]) - datetime.now(LIMA) <= timedelta(days=30)
    e = cli.post("/plan/desafiliar", headers={"X-Token": r["token"]}).json()
    assert e["plan"] == "plus" and not e["renueva"]
    assert e["devolucion"] == 29.90                                       # solo la primera, aún pendiente


def test_despues_de_7_dias_sigue_hasta_que_vence(cli):
    s = sesion(cli)
    t = {"X-Token": activar(cli, pagar(cli, vender(cli, s)).json()["codigo"]).json()["token"]}
    adelantar(8)
    e = cli.post("/plan/desafiliar", headers=t).json()
    assert (e["plan"], e["devolucion"], e["renueva"]) == ("plus", 0, False)


def test_renovar_suma_30_dias_sin_codigo(cli):
    s = sesion(cli)
    r = activar(cli, pagar(cli, vender(cli, s)).json()["codigo"]).json()
    adelantar(8)
    p = pagar(cli, vender(cli, s), "OP-000002").json()
    assert p == {"estado": "activa", "codigo": ""}
    e = cli.get("/plan", headers={"X-Token": r["token"]}).json()
    assert datetime.fromisoformat(e["vence"]) - datetime.fromisoformat(r["plan"]["vence"]) == timedelta(days=30)


def test_sin_pago_completo_no_hay_codigo(cli):
    s = sesion(cli)
    vid = vender(cli, s)
    assert pagar(cli, vid, monto=29.90).status_code == 400                # falta la activación asistida
    assert cli.post(f"/ventas/{vid}/pago", headers=s, json={"operacion": "OP-000001", "monto": 29.9}).status_code == 401
    assert cli.post(f"/ventas/{vid}/codigo", headers=LLAVE).status_code == 400
    assert pagar(cli, vid).status_code == 200
    assert pagar(cli, vid, "OP-000009").status_code == 400                # ya no está por pagar
    otra = vender(cli, s, "912345678")
    assert pagar(cli, otra).status_code == 400                            # operación repetida


def test_pagos_a_la_vez_dan_un_solo_codigo():
    async def prueba():
        v = Ventas(AlmacenVentas(), main.planes.__class__())
        venta = await v.registrar("X", "Ana Ríos", CEL, "basico", True)
        r = await asyncio.gather(*[v.confirmar_pago(venta["id"], f"OP-00000{i}", 39.9) for i in range(5)],
                                 return_exceptions=True)
        assert sum(isinstance(x, tuple) for x in r) == 1
    main.config.planes_token, antes = "x", main.config.planes_token
    try:
        asyncio.run(prueba())
    finally:
        main.config.planes_token = antes


def test_codigo_nuevo_anula_el_anterior_y_no_reinicia_la_prueba(cli):
    vid = vender(cli, sesion(cli))
    viejo = pagar(cli, vid).json()["codigo"]
    nuevo = cli.post(f"/ventas/{vid}/codigo", headers=LLAVE).json()["codigo"]
    assert activar(cli, viejo).status_code == 401
    a = activar(cli, nuevo).json()
    b = activar(cli, cli.post(f"/ventas/{vid}/codigo", headers=LLAVE).json()["codigo"]).json()   # cambió de teléfono
    assert a["plan"]["garantia_hasta"] == b["plan"]["garantia_hasta"] and a["plan"]["vence"] == b["plan"]["vence"]
    assert cli.get("/plan", headers={"X-Token": a["token"]}).status_code == 401


def test_pago_y_no_activo_tambien_se_devuelve(cli):
    s = sesion(cli)
    vid = vender(cli, s)
    codigo = pagar(cli, vid).json()["codigo"]
    assert cli.post(f"/ventas/{vid}/cancelar", headers=s).status_code == 400   # el vendedor no puede
    assert cli.post(f"/ventas/{vid}/anular", headers=LLAVE).json()["estado"] == "devolucion"
    assert cli.get("/ventas/panel", headers=LLAVE).json()["ventas"][0]["devolver"] == 29.90
    assert activar(cli, codigo).status_code == 401


def test_bloqueo_por_intentos(cli):
    for _ in range(5):
        assert cli.post("/ventas/entrar", json={"codigo": "MARIA01", "clave": "mala"}).status_code == 401
    assert cli.post("/ventas/entrar", json={"codigo": "MARIA01", "clave": "secreta1"}).status_code == 429
    for _ in range(5):
        assert activar(cli, "AAAA-2222").status_code == 401
    assert activar(cli, "AAAA-2222").status_code == 429


def test_cada_vendedor_ve_lo_suyo_y_apagarlo_lo_saca(cli):
    s = sesion(cli)
    vid = vender(cli, s)
    cli.post("/ventas/vendedores", headers=LLAVE, json={"codigo": "luis02", "nombre": "Luis", "clave": "secreta2"})
    otro = sesion(cli, "LUIS02", "secreta2")
    assert cli.get("/ventas/mias", headers=otro).json()["ventas"] == []
    assert cli.post(f"/ventas/{vid}/cancelar", headers=otro).status_code == 404
    cli.post("/ventas/vendedores", headers=LLAVE, json={"codigo": "MARIA01", "nombre": "María", "activo": False})
    assert cli.get("/ventas/mias", headers=s).status_code == 401
    for mala in ({}, {"X-Sesion": "MARIA01|9999999999|x"}, {"X-Sesion": "a|b"}):
        assert cli.get("/ventas/mias", headers=mala).status_code == 401
    assert cli.get("/ventas/panel", headers=otro).status_code == 401


def test_registro_valida(cli):
    s = sesion(cli)
    base = {"nombre": "Ana Ríos", "celular": CEL, "plan": "plus", "acepta": True}
    for cambio in ({"acepta": False}, {"celular": "12345"}, {"plan": "prueba"}, {"plan": "vip"}, {"nombre": ""}):
        assert cli.post("/ventas", headers=s, json=base | cambio).status_code == 400
    vender(cli, s)
    assert cli.post("/ventas", headers=s, json=base).status_code == 400        # ya tiene una por pagar


def yapear(c, monto, codigo, cuando=None):
    ms = int(((cuando or datetime.now(LIMA)) + timedelta(seconds=1)).timestamp() * 1000)
    return c.post("/ventas/yape/aviso", headers={"X-Token": "token-yape"}, json={
        "title": "Confirmación de Pago", "postTime": ms,
        "text": f"Ana Rios te envió un pago por S/ {monto}. El cód. de seguridad es: {codigo}"}).json()


@pytest.mark.parametrize("aviso_primero", [True, False])
def test_yape_confirma_solo(cli, aviso_primero):
    s = sesion(cli)
    vid = vender(cli, s)
    declarar = lambda c: cli.post(f"/ventas/{vid}/yape", headers=s, json={"codigo": c})   # noqa: E731
    if aviso_primero:
        assert yapear(cli, "49.90", "123") == {"ok": True, "confirmada": False}
        r = declarar("123")
        assert r.json() == {"estado": "pagada"}
    else:
        assert declarar("123").json() == {"estado": "por_pagar"}
        assert yapear(cli, "19.90", "123")["confirmada"] is False              # otro monto
        assert yapear(cli, "49.90", "123")["confirmada"] is True
    assert main.estado["avisos"].dichos[-1][0] == "aduana_codigo"
    # El mismo Yape no paga otra venta
    otra = vender(cli, s, "912345678")
    assert cli.post(f"/ventas/{otra}/yape", headers=s, json={"codigo": "123"}).json() == {"estado": "por_pagar"}


def test_yape_no_se_adivina_ni_se_inventa(cli):
    s = sesion(cli)
    vid = vender(cli, s)
    yapear(cli, "49.90", "777")
    for n in range(5):
        cli.post(f"/ventas/{vid}/yape", headers=s, json={"codigo": f"00{n}"})
    assert cli.post(f"/ventas/{vid}/yape", headers=s, json={"codigo": "777"}).status_code == 429
    assert cli.post("/ventas/yape/aviso", headers={"X-Token": "otro"}, json={}).status_code == 401


def test_el_token_del_cliente_no_abre_lo_demas(cli):
    t = {"X-Token": activar(cli, pagar(cli, vender(cli, sesion(cli))).json()["codigo"]).json()["token"]}
    assert cli.post("/rechazo", headers=t, json={"numero": "999111222"}).status_code == 200
    assert main.correlador.resolver_ya("999111222").usuario_id == "cli-" + CEL
    assert cli.post("/decision/x", headers=t, json={"decision": "si", "celular": CEL}).status_code == 401
    assert cli.get("/plan", headers={"X-Token": "token-central"}).status_code == 200
    assert cli.post("/plan/desafiliar", headers={"X-Token": "token-central"}).status_code == 401


def test_paginas_y_audios(cli):
    for ruta in ("/vendedor", "/panel", "/demo"):
        r = cli.get(ruta)
        assert r.status_code == 200 and "script-src 'self'" in r.headers["content-security-policy"]
    js = cli.get("/vendedor/llamada.js").text
    archivos = set(re.findall(r'archivo: "([\w-]+)"', js)) | set(re.findall(r'\["((?:[pfj]\d\d[ab]?|risa-final))",', js))
    assert len(archivos) == 3 + 3 + 6 + 8 + 1
    for a in archivos:
        assert cli.get(f"/vendedor/audio/{a}.mp3").status_code == 200, a
    assert cli.get("/vendedor/%2e%2e/app/config.py").status_code == 404


def test_se_guarda_en_disco(tmp_path):
    ruta = str(tmp_path / "ventas.json")
    asyncio.run(AlmacenVentas(ruta).guardar("vendedores", {"codigo": "A01", "nombre": "A"}))
    assert asyncio.run(AlmacenVentas(ruta).leer("vendedores", "A01"))["nombre"] == "A"


def test_supabase_pide_lo_correcto():
    pedidos = []

    def servidor(req):
        pedidos.append(req)
        return httpx.Response(200, json=[])
    a = AlmacenVentasSupabase("https://x.supabase.co/", "k")
    a.cliente = httpx.AsyncClient(transport=httpx.MockTransport(servidor))

    async def usar():
        await a.buscar("yapes", usado=False, codigo="123")
        await a.guardar("cuentas", {"celular": CEL})
    asyncio.run(usar())
    assert str(pedidos[0].url) == "https://x.supabase.co/rest/v1/aduana_yapes?usado=eq.false&codigo=eq.123"
    assert pedidos[1].url.path == "/rest/v1/aduana_cuentas" and "merge-duplicates" in pedidos[1].headers["prefer"]


def test_apagado_sin_llave(monkeypatch):
    monkeypatch.setattr(main.config, "planes_token", "")
    with pytest.raises(VentaInvalida):
        asyncio.run(Ventas().entrar("MARIA01", "secreta1"))
    assert TestClient(main.api).get("/ventas/panel").status_code == 401


def test_codigos_distintos():
    assert len({nuevo_codigo() for _ in range(500)}) == 500


def test_un_pago_devuelto_no_vuelve_a_encender_el_plan(cli):
    codigo = pagar(cli, vender(cli, sesion(cli)), op="op-000001").json()["codigo"]
    t = {"X-Token": activar(cli, codigo).json()["token"]}
    assert cli.post("/plan/desafiliar", headers=t).json()["plan"] == ""
    vence = (datetime.now(LIMA) + timedelta(days=30)).isoformat()
    r = cli.post("/plan/activar", headers=LLAVE, json={
        "usuario_id": "cli-" + CEL, "plan": "plus", "vence": vence, "operacion": "OP-000001", "monto": 29.90})
    assert r.status_code == 400 and "devuelto" in r.json()["detail"]


def test_renovar_con_otro_plan_suma_el_mes(cli):
    """El tope de días por pago cuenta desde lo que ya tenía pagado, no desde hoy."""
    s = sesion(cli)
    codigo = pagar(cli, vender(cli, s)).json()["codigo"]
    t = {"X-Token": activar(cli, codigo).json()["token"]}
    assert pagar(cli, vender(cli, s, plan="full"), op="OP-000002", monto=39.90).status_code == 200
    p = cli.get("/plan", headers=t).json()
    assert p["plan"] == "full" and datetime.fromisoformat(p["vence"]) - datetime.now(LIMA) > timedelta(days=66)


@pytest.mark.parametrize("plan,total", [("basico", 39.90), ("plus", 49.90), ("full", 59.90)])
def test_la_activacion_asistida_se_suma_una_sola_vez(cli, plan, total):
    s = sesion(cli)
    vid = vender(cli, s, plan=plan)
    v = cli.get("/ventas/mias", headers=s).json()["ventas"][0]
    assert (v["monto"], v["asistida"], v["devolver"]) == (total, 20, round(total - 20, 2))
    t = {"X-Token": activar(cli, pagar(cli, vid, monto=total).json()["codigo"]).json()["token"]}
    cli.post("/plan/desafiliar", headers=t)
    vender(cli, s, plan=plan)                                             # vuelve: ya la pagó
    v = next(v for v in cli.get("/ventas/mias", headers=s).json()["ventas"] if v["estado"] == "por_pagar")
    assert (v["monto"], v["asistida"]) == (round(total - 20, 2), 0)


def test_una_venta_vencida_no_deja_cobrarla_dos_veces(cli):
    s = sesion(cli)
    vieja = vender(cli, s)
    ventas.almacen.datos["ventas"][vieja]["creada"] = (datetime.now(LIMA) - timedelta(days=4)).isoformat()
    vender(cli, s)
    assert pagar(cli, vieja).status_code == 400


def test_se_llama_activacion_asistida_en_todas_partes(cli):
    raiz = Path(__file__).resolve().parents[2]
    textos = [cli.get("/vendedor").text, cli.get("/vendedor/vendedor.js").text, cli.get("/vendedor/demo.js").text, cli.get("/terminos").text,
              (raiz / "android/app/src/main/res/values/strings.xml").read_text("utf-8")]
    for t in textos:
        assert "activación asistida" in t.lower() and "inscripción" not in t.lower()
        assert not re.search(r"descarga(?!r versión en PDF)", t, re.I)
    assert f"S/ {ACTIVACION_ASISTIDA:.2f}" in textos[3]
    assert f"S/ {ACTIVACION_ASISTIDA:.2f}".replace(".", ",") in textos[4]


def debe(c, codigo="MARIA01"):
    return next(v["comisiones"] for v in c.get("/ventas/panel", headers=LLAVE).json()["vendedores"]
                if v["codigo"] == codigo)


def pasan(dias):
    adelantar(dias)
    for v in ventas.almacen.datos["ventas"].values():
        if v["comision_desde"]:
            v["comision_desde"] = (datetime.fromisoformat(v["comision_desde"]) - timedelta(days=dias)).isoformat()


def test_comision_15_por_cliente_nuevo_y_1_por_renovacion(cli):
    s = sesion(cli)
    codigo = pagar(cli, vender(cli, s)).json()["codigo"]
    assert debe(cli) == {"espera": 15, "ganada": 0, "pagada": 0}
    activar(cli, codigo)
    pasan(6)
    assert debe(cli)["ganada"] == 0
    pasan(2)
    assert debe(cli) == {"espera": 0, "ganada": 15, "pagada": 0}
    # Renueva con otro vendedor: el sol es de quien trajo al cliente
    cli.post("/ventas/vendedores", headers=LLAVE, json={"codigo": "luis02", "nombre": "Luis", "clave": "secreta2"})
    otro = sesion(cli, "LUIS02", "secreta2")
    assert pagar(cli, vender(cli, otro), "OP-000002", 29.90).status_code == 200
    assert debe(cli)["ganada"] == 16 and debe(cli, "LUIS02")["ganada"] == 0
    assert "comision" not in cli.get("/ventas/mias", headers=otro).json()["ventas"][0]
    paga = lambda m, h=LLAVE: cli.post("/ventas/vendedores/MARIA01/comision", headers=h,   # noqa: E731
                                       json={"operacion": "PAGO-001", "monto": m}).status_code
    assert (paga(16, s), paga(15), paga(16), paga(16)) == (401, 400, 200, 400)
    assert cli.get("/ventas/mias", headers=s).json()["comisiones"] == {"espera": 0, "ganada": 0, "pagada": 16}


def test_si_se_desafilia_en_los_7_dias_no_hay_comision(cli):
    s = sesion(cli)
    t = {"X-Token": activar(cli, pagar(cli, vender(cli, s)).json()["codigo"]).json()["token"]}
    pagar(cli, vender(cli, s), "OP-000002", 29.90)                        # renovó dentro de los 7 días
    assert debe(cli) == {"espera": 16, "ganada": 0, "pagada": 0}
    cli.post("/plan/desafiliar", headers=t)
    assert debe(cli) == {"espera": 0, "ganada": 0, "pagada": 0}
    activar(cli, pagar(cli, vender(cli, s), "OP-000003", 29.90).json()["codigo"])   # vuelve y ya no hay devolución
    assert debe(cli)["ganada"] == 15


def test_si_cancela_despues_de_la_prueba_se_pierde_solo_lo_no_cobrado(cli):
    s = sesion(cli)
    t = {"X-Token": activar(cli, pagar(cli, vender(cli, s)).json()["codigo"]).json()["token"]}
    pasan(8)
    assert cli.post("/ventas/vendedores/MARIA01/comision", headers=LLAVE, json={"operacion": "PAGO-001", "monto": 15}).status_code == 200
    pagar(cli, vender(cli, s), "OP-000002", 29.90)
    assert debe(cli) == {"espera": 0, "ganada": 1, "pagada": 15}
    assert cli.post("/plan/desafiliar", headers=t).status_code == 200
    assert debe(cli) == {"espera": 0, "ganada": 0, "pagada": 15}


def test_los_videos_de_las_demos_aparecen_solo_si_estan(cli, tmp_path, monkeypatch):
    monkeypatch.setattr(main.config, "descargas_dir", str(tmp_path))
    assert cli.get("/demo/datos").json()["videos"] == [] and cli.get("/vendedor/video/2.mp4").status_code == 404
    (tmp_path / "aduana-demo-2.mp4").write_bytes(b"0123456789")
    (tmp_path / "otro.mp4").write_bytes(b"x")
    assert cli.get("/demo/datos").json()["videos"] == [2]
    r = cli.get("/vendedor/video/2.mp4", headers={"Range": "bytes=2-4"})      # el iPhone no reproduce sin esto
    assert (r.status_code, r.content, r.headers["content-type"]) == (206, b"234", "video/mp4")
    assert cli.get("/vendedor/video/3.mp4").status_code == 404


def test_la_demo_del_cliente_es_publica_y_aprende_nombra_los_botones_de_la_app(cli):
    d = cli.get("/demo/datos").json()
    assert d["asistida"] == ACTIVACION_ASISTIDA and [p["clave"] for p in d["planes"]] == ["basico", "plus", "full"]
    res = Path(__file__).resolve().parents[2] / "android/app/src/main/res/layout"
    app = "".join((res / f"activity_{n}.xml").read_text("utf-8") for n in ("main", "activar", "planes"))
    botones = [b for b in re.findall("«([^»]+)»", cli.get("/vendedor").text)
               if b.startswith(("Activar", "Hacer", "Permitir"))]
    assert len(botones) == 4 and all(b in app for b in botones), botones
    # La demo 2 la ve el cliente: nada de comisiones, y su celular de ejemplo usa los textos de la app
    demo2 = "".join(cli.get(f"/vendedor/{a}.js").text for a in ("demo", "llamada", "celular", "cliente"))
    assert "Tu comisión" not in demo2 and "whatsapp" not in cli.get("/vendedor/celular.js").text.lower()
    planes = (res.parents[1] / "java/pe/aduanaia/app/Planes.kt").read_text("utf-8")
    for t in ("Y hoy tienes 1 troleada gratis", "Tu troleada gratis de hoy ya se usó", "Prueba con devolución hasta el",
              "te devolvemos el mes que pagaste. La activación asistida no se devuelve."):
        assert t in demo2 and t in planes, t
