"""Seguridad de Secretaria VIP: cifrado, sesiones, borrar cuenta, borrado automático y topes contra abuso.

Las pruebas marcadas «base_real» corren contra Postgres + PostgREST si existe POSTGREST_URL (ver
docs/seguridad-secretaria.md); sin eso se saltan."""

import asyncio
import json
import os
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient

from secretaria import activacion, bloqueos, calendario, cifrado, cobro, cuenta, retencion, yape
from secretaria.acceso_app import CODIGOS_POR_DIA, Accesos, BuscadorDeSesiones, Sesion
from secretaria.libreta import LIMA, BaseNoDisponible, LibretaMemoria, LibretaSupabase, clave_correcta
from secretaria.modelos import Cita, Ficha, LlamadaDia, Recado, Tarea

T0 = datetime(2026, 12, 16, 15, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _reloj_de_verdad(monkeypatch):
    """Las pruebas del simulador dejan puesto su reloj en los módulos; aquí se usa el de verdad."""
    import sys
    for nombre, mod in list(sys.modules.items()):
        if nombre.startswith("secretaria."):
            for clase, buena in (("datetime", datetime), ("date", date)):
                if getattr(getattr(mod, clase, None), "__name__", "") in ("_Reloj", "_Hoy"):
                    monkeypatch.setattr(mod, clase, buena)


def correr(c):
    return asyncio.run(c)


def ficha(cid="medico-1", movil="987654321", **k):
    return Ficha(cliente_id=cid, negocio="Consultorio", profesional="el doctor Pérez", nombre="Pedro Pérez",
                 movil=movil, **k)


@pytest.fixture
def clave(monkeypatch):
    c = Fernet.generate_key().decode()
    monkeypatch.setenv("SECRETARIA_CLAVE_DATOS", c)
    return c


class Avisos:
    def __init__(self):
        self.enviados = []

    async def enviar(self, evento, datos):
        self.enviados.append((evento, datos))


# ---------- cifrado ----------
def test_lo_delicado_viaja_cifrado_y_vuelve_igual(clave):
    fila = {"cliente_id": "medico-1", "para_nombre": "Ana Ríos", "texto": "su biopsia salió bien", "clave": ""}
    c = cifrado.cifrar_fila("secretaria_recados", fila)
    assert "biopsia" not in json.dumps(c) and "Ana" not in json.dumps(c)
    assert c["cliente_id"] == "medico-1" and c["clave"] == ""
    assert cifrado.descifrar_fila("secretaria_recados", c) == fila
    f = {"dni": "41234567", "contactos": {"Ana": "9"}, "pase_directo": [], "plan": "vip_75"}
    c = cifrado.cifrar_fila("secretaria_clientes", f)
    assert "41234567" not in json.dumps(c) and "Ana" not in json.dumps(c) and c["pase_directo"] == []
    assert c["dni_huella"] == cifrado.huella("41234567")
    vuelta = cifrado.descifrar_fila("secretaria_clientes", c)
    assert {k: vuelta[k] for k in f} == f


def test_cambiar_de_clave_no_pierde_lo_guardado(monkeypatch, clave):
    viejo, h = cifrado.cifrar("hola"), cifrado.huella("41234567")
    nueva = Fernet.generate_key().decode()
    monkeypatch.setenv("SECRETARIA_CLAVE_DATOS", f"{nueva},{clave}")
    assert cifrado.descifrar(viejo) == "hola" and cifrado.huella("41234567") == h
    monkeypatch.setenv("SECRETARIA_CLAVE_DATOS", nueva)
    with pytest.raises(cifrado.DatosIlegibles):
        cifrado.descifrar(viejo)


def test_la_libreta_de_supabase_manda_todo_cifrado(clave):
    vistos = []

    def base(req):
        vistos.append(req)
        return httpx.Response(201, json=[json.loads(req.content)] if req.content else [])

    lib = LibretaSupabase("https://x.supabase.co", "llave")
    lib.c = httpx.AsyncClient(transport=httpx.MockTransport(base))

    async def flujo():
        r = await lib.crear_recado(Recado("", "medico-1", "Ana Ríos", "biopsia"))
        await lib.registrar_llamada(LlamadaDia("medico-1", datetime.now(LIMA), "955000111", "secretaria", "Ana", "biopsia"))
        await lib.guardar_ficha(ficha(dni="41234567", clave_jefe="girasol"))
        await lib.ficha_por_dni("41234567")
        return r
    assert correr(flujo()).texto == "biopsia" and len(vistos) == 4
    todo = " ".join(str(v.url) + v.content.decode() for v in vistos)
    for secreto in ("biopsia", "Ana", "955000111", "41234567", "girasol"):
        assert secreto not in todo


# ---------- arranque ----------
def test_con_base_de_datos_no_arranca_sin_claves_fuertes(monkeypatch, clave):
    from types import SimpleNamespace as N

    from secretaria.arranque import exigir, problemas
    bien = N(api_token="a" * 32, app_pimienta="b" * 32, yape_token="c" * 32)
    monkeypatch.delenv("CLAVE_PRUEBA", raising=False)
    lib = LibretaSupabase("https://x.supabase.co", "llave")
    exigir(bien, lib)
    exigir(N(api_token="", app_pimienta="", yape_token=""), LibretaMemoria())   # ensayo: no exige
    assert problemas(N(api_token="a" * 32, app_pimienta="b" * 32, yape_token="a" * 32))
    monkeypatch.setenv("CLAVE_PRUEBA", "x" * 24)
    with pytest.raises(SystemExit, match="CLAVE_PRUEBA"):
        exigir(bien, lib)
    monkeypatch.delenv("CLAVE_PRUEBA")
    monkeypatch.setenv("SECRETARIA_CLAVE_DATOS", "corta")
    with pytest.raises(SystemExit, match="CLAVE_DATOS"):
        exigir(bien, lib)


# ---------- app: sesiones y borrar cuenta ----------
@pytest.fixture
def app(monkeypatch, tmp_path):
    from secretaria.api_app import crear_router
    monkeypatch.setattr(retencion, "CARPETA_BUZON", str(tmp_path))
    for n in ("medico-1-955-1.wav", "medico-1--2.wav", "medico-1-b-955-1.wav"):
        (tmp_path / n).write_bytes(b"x")
    lib = LibretaMemoria([ficha(dni="41234567"), ficha("medico-1-b", "912345678", referido_por="medico-1")])
    avisos = Avisos()
    estado = {"libreta": lib, "avisos": avisos}
    api = FastAPI()
    api.include_router(crear_router(estado))
    cli = TestClient(api)

    def entrar(cel="987654321", equipo="Samsung"):
        cli.post("/app/codigo", json={"celular": cel})
        cod = [d for e, d in avisos.enviados if e == "app_codigo"][-1]["codigo"]
        r = cli.post("/app/entrar", json={"celular": cel, "codigo": cod, "equipo": equipo})
        return {"Authorization": f"Bearer {r.json()['llave']}"}
    return cli, lib, avisos, estado, entrar, tmp_path


def test_ver_y_cerrar_una_sesion_sin_tocar_las_de_otro(app):
    cli, _, avisos, _, entrar, _ = app
    a, b, otro = entrar(), entrar(equipo="Xiaomi http://malo.pe"), entrar("912345678")
    aviso = [d for e, d in avisos.enviados if e == "app_entrada"][1]
    assert aviso["celular"] == "987654321" and "://" not in aviso["texto"]
    lista = cli.get("/app/sesiones", headers=a).json()["sesiones"]
    assert len(lista) == 2 and [x["esta"] for x in lista] == [True, False]
    ajena = cli.get("/app/sesiones", headers=otro).json()["sesiones"][0]["id"]
    assert cli.post("/app/sesiones/cerrar", json={"id": ajena}, headers=a).status_code == 404
    assert cli.post("/app/sesiones/cerrar", json={"id": lista[1]["id"]}, headers=a).status_code == 200
    assert cli.get("/app/yo", headers=b).status_code == 401
    assert cli.get("/app/yo", headers=a).status_code == cli.get("/app/yo", headers=otro).status_code == 200


def test_borrar_cuenta_borra_todo_lo_suyo_y_nada_ajeno(app):
    cli, lib, avisos, _, entrar, carpeta = app
    hoy = datetime.now(LIMA)
    for cid in ("medico-1", "medico-1-b"):
        correr(lib.crear_recado(Recado("", cid, "Ana Ríos", "x")))
        correr(lib.guardar_cita(Cita(cid, hoy, hoy, "Ana")))
        correr(lib.registrar_llamada(LlamadaDia(cid, hoy, "9", "secretaria")))
        correr(lib.crear_tarea(Tarea(cid, "x", hoy.date())))
        correr(lib.sumar_segundos(cid, 30))
        correr(lib.registrar_pago(cid, "vip_75", 75.9, hoy, [], "op-" + cid))
    assert cli.post("/app/borrar-cuenta", json={}).status_code == 401
    a, otro = entrar(), entrar("912345678")
    assert cli.post("/app/borrar-cuenta", json={"cliente_id": "medico-1-b"}, headers=a).status_code == 200
    assert cli.get("/app/yo", headers=a).status_code == 401 and cli.get("/app/yo", headers=otro).status_code == 200
    assert list(lib.fichas) == ["medico-1-b"] and lib.fichas["medico-1-b"].referido_por == ""
    for lista in (lib._recados.values(), lib.citas, lib.llamadas, lib.tareas):
        assert {x.cliente_id for x in lista} == {"medico-1-b"}
    assert {k[0] for k in lib.segundos} == {"medico-1-b"}
    assert [p[0].split("-")[0] for p in lib.pagos] == ["baja", "medico"]      # el pago queda, sin su nombre
    assert [x.name for x in carpeta.iterdir()] == ["medico-1-b-955-1.wav"]
    assert avisos.enviados[-1][0] == "app_cuenta_borrada" and "##004#" in avisos.enviados[-1][1]["texto"]
    assert correr(lib.baja_de_dni("41234567")) and correr(lib.baja_de_dni("40000000")) is None


def test_si_la_base_falla_no_se_dice_borrado_ni_se_saca_a_nadie(app, monkeypatch):
    cli, lib, avisos, _, entrar, _ = app
    a = entrar()

    async def falla(*_):
        raise BaseNoDisponible("x")
    monkeypatch.setattr(lib, "borrar_cliente", falla)
    assert cli.post("/app/borrar-cuenta", json={}, headers=a).status_code == 503
    assert cli.get("/app/yo", headers=a).status_code == 200
    assert "app_cuenta_borrada" not in [e for e, _ in avisos.enviados]
    monkeypatch.setattr(lib, "sesion_app", falla)
    assert cli.get("/app/yo", headers={"Authorization": "Bearer otra"}).status_code == 503


def test_tope_de_codigos_por_dia_y_de_intentos_por_ip():
    a, t, dados = Accesos("p"), T0, 0
    for _ in range(40):
        dados += bool(a.pedir_codigo("987654321", "c", ahora=t))
        t += timedelta(minutes=20)
    assert dados == CODIGOS_POR_DIA
    assert sum(a.puede_probar("1.2.3.4", T0) for _ in range(50)) == 30 and a.puede_probar("5.6.7.8", T0)


# ---------- WhatsApp: celular perdido, clave del jefe ----------
def test_cerrar_sesiones_por_whatsapp_tambien_cambia_el_enlace_del_calendario(monkeypatch):
    from app.config import config
    from secretaria.api import crear_router
    monkeypatch.setattr(config, "api_token", "t" * 32)
    f = ficha()
    acc = Accesos("p")
    llave, _ = acc.entrar("987654321", acc.pedir_codigo("987654321", "medico-1"))
    estado = {"libreta": LibretaMemoria([f]), "avisos": Avisos(), "accesos": acc}
    api = FastAPI()
    api.include_router(crear_router(estado, lambda _t: None, lambda _r: None))
    cli = TestClient(api)
    vieja = calendario.enlace("", "medico-1", config.api_token)
    assert cli.get(vieja).status_code == 200
    r = cli.post("/secretaria/whatsapp", json={"cliente_id": "medico-1", "texto": "Cerrar sesiones"}).json()
    assert "Cerré su app" in r["respuesta"] and acc.sesion(llave) is None
    assert cli.get(vieja).status_code == 404
    assert cli.get(calendario.enlace("", "medico-1", config.api_token, f.calendario_version)).status_code == 200
    r = cli.post("/secretaria/whatsapp", json={"cliente_id": "medico-1", "texto": "mi clave: girasol azul"}).json()
    assert f.clave_jefe == "girasol azul" and "girasol" not in r["respuesta"]
    assert "entre 5 y 40" in cuenta.poner_clave(f, "mi clave: de la") and f.clave_jefe == "girasol azul"
    monkeypatch.setattr(config, "api_token", "")       # sin clave del servidor el enlace sería adivinable
    assert cli.get(calendario.enlace("", "medico-1", "", f.calendario_version)).status_code == 404


# ---------- llamadas ----------
class P:
    def __init__(self, **a):
        self.arguments, self.res = a, None

    async def result_callback(self, r):
        self.res = r


def sesion_de(f, lib, avisos=None):
    from secretaria.llamada import SesionSecretaria
    s = SesionSecretaria(cfg=None, libreta=lib, avisos=avisos or Avisos())
    s.ficha, s.numero = f, "955000111"
    return s


def test_quien_prueba_nombres_no_pesca_recados_ajenos():
    f, lib = ficha(), LibretaMemoria([ficha()])
    rec = correr(lib.crear_recado(Recado("", "medico-1", "Ana Ríos", "su biopsia")))
    s = sesion_de(f, lib)

    def dice(nombre):
        p = P(nombre_completo=nombre)
        correr(s.h_identificar(p))
        return p.res["recados"]
    p = P(id=rec.id)
    correr(s.h_entregado(p))
    assert not p.res["ok"]                                   # no lo ha oído: no lo puede dar por entregado
    for n in ("Luis Díaz", "Rosa Paz", "Eva Sol"):
        assert dice(n) == "ninguno"
    assert dice("Ana Ríos") == "ninguno"
    s = sesion_de(f, lib)
    assert dice("Ana Ríos") != "ninguno"
    correr(s.h_entregado(p))
    assert p.res["ok"]


def test_clave_del_jefe_se_bloquea_aunque_vuelvan_a_llamar(monkeypatch):
    monkeypatch.setattr(bloqueos, "_fallos", {})
    f, avisos = ficha(clave_jefe="girasol"), Avisos()

    async def flujo():
        for _ in range(2):                                    # dos llamadas de 3 intentos
            s = sesion_de(f, LibretaMemoria([f]), avisos)
            s.jefe = True
            for _ in range(5):
                await s.h_clave(P(clave="rosa"))
            await asyncio.sleep(0)
        s = sesion_de(f, LibretaMemoria([f]), avisos)
        s.jefe, p = True, P(clave="girasol")
        await s.h_clave(p)
        return p.res["ok"]
    assert correr(flujo()) is False
    assert [e for e, _ in avisos.enviados] == ["secretaria_clave_bloqueada"]
    assert not bloqueos.bloqueado("medico-1", time.time() + 3601)


def test_sin_clave_no_se_lee_el_dia_por_telefono():
    f = ficha()
    s = sesion_de(f, LibretaMemoria([f]))
    s.jefe = s.jefe_verificado = True                         # solo coincide el número, que se puede falsificar
    p = P()
    correr(s.h_mi_dia(p))
    assert "llamadas" not in p.res and "mi clave" in p.res["error"]
    f.clave_jefe = "girasol"
    correr(s.h_mi_dia(p))
    assert "llamadas" in p.res
    assert not clave_correcta("", "de la")


# ---------- Yape ----------
def test_captura_sin_codigo_no_se_queda_con_el_pago_de_otro():
    ahora = datetime.now(LIMA)
    aviso = yape.leer_aviso("Rosa Díaz te envió un pago por S/ 75.90. El cód. de seguridad es: 123", ahora)
    falsa = yape.Yapeo(75.90, "Rosa Díaz", "987654321", "", ahora, "captura")
    assert not yape.calza(falsa, aviso, por_monto=True)
    falsa.codigo = "999"
    assert not yape.calza(falsa, aviso, por_monto=True)
    falsa.codigo = "123"
    assert yape.calza(falsa, aviso, por_monto=True)


def test_tope_de_capturas_por_dia(monkeypatch):
    from app.config import config
    from secretaria import api as mod
    monkeypatch.setattr(config, "google_api_key", "x")
    n = iter(range(100))

    async def leer(*_a):
        return yape.Yapeo(75.90, "", "", "", datetime.now(LIMA), "captura", codigo=f"{next(n):03d}")
    monkeypatch.setattr(yape, "leer_captura", leer)
    lib = LibretaMemoria([ficha()])
    api = FastAPI()
    api.include_router(mod.crear_router({"libreta": lib, "avisos": Avisos()}, lambda _t: None, lambda _r: None))
    cli = TestClient(api)
    for _ in range(9):
        r = cli.post("/secretaria/yape/captura?celular=987654321", content=b"x", headers={"content-type": "image/png"})
    assert "Una persona" in r.json()["respuesta"] and len(lib.yapeos) == mod.MAX_CAPTURAS_DIA


# ---------- borrado automático ----------
def test_borrado_automatico(monkeypatch, tmp_path):
    monkeypatch.setattr(retencion, "CARPETA_BUZON", str(tmp_path))
    for nombre, dias in (("a-1-1.wav", 31), ("b-1-1.wav", 29), ("nota.txt", 99)):
        (tmp_path / nombre).write_bytes(b"x")
        os.utime(tmp_path / nombre, (time.time() - dias * 86400,) * 2)
    ahora = datetime.now(LIMA)
    lib = LibretaMemoria([ficha()])
    lib.llamadas = [LlamadaDia("medico-1", ahora - timedelta(days=d), "9", "secretaria") for d in (1, 179, 181)]
    for r in (Recado("a", "medico-1", "A B", "x", entregado=ahora - timedelta(days=31)),
              Recado("b", "medico-1", "A B", "x"), Recado("c", "medico-1", "A B", "x", vence=ahora - timedelta(days=31))):
        correr(lib.crear_recado(r))
    correr(retencion.limpiar(lib))
    assert sorted(x.name for x in tmp_path.iterdir()) == ["b-1-1.wav", "nota.txt"]
    assert len(lib.llamadas) == 2 and list(lib._recados) == ["b"]


def test_mensajes_de_voz_quedan_cifrados(monkeypatch, tmp_path, clave):
    monkeypatch.setattr(retencion, "CARPETA_BUZON", str(tmp_path))
    viejo, nuevo = tmp_path / "medico-1-955-1.wav", tmp_path / "medico-1-955-2.wav"
    for a in (viejo, nuevo):
        a.write_bytes(b"RIFF voz de Ana")
    hora = time.time() - 600
    os.utime(viejo, (hora, hora))
    assert retencion.cifrar_audios() == 1 and nuevo.exists() and not viejo.exists()   # el nuevo aún se graba
    c = tmp_path / "medico-1-955-1.wav.c1"
    assert b"Ana" not in c.read_bytes() and retencion.leer_audio(c) == b"RIFF voz de Ana"
    assert abs(c.stat().st_mtime - hora) < 1
    assert retencion.borrar_audios_de("medico-1") == 2 and not list(tmp_path.iterdir())


# ---------- servidor ----------
def test_el_servidor_no_publica_su_mapa_y_corta_lo_gigante(monkeypatch):
    from app import blindaje, main
    cli = TestClient(main.api)
    assert [cli.get(r).status_code for r in ("/docs", "/redoc", "/openapi.json")] == [404] * 3
    r = cli.get("/salud")
    assert r.status_code == 200 and r.headers["x-content-type-options"] == "nosniff"
    grande = b"x" * (blindaje.MAX_CUERPO + 1)
    assert cli.post("/app/codigo", content=grande).status_code == 413

    def a_trozos():                                           # sin Content-Length
        for _ in range(14):
            yield b"x" * 1024 * 1024
    assert cli.post("/app/codigo", content=a_trozos()).status_code == 413


def test_los_registros_no_llevan_codigos_ni_recados():
    from loguru import logger

    from app.avisos import Avisos as AvisosReales
    salida = []
    h = logger.add(lambda m: salida.append(str(m)))
    try:
        correr(AvisosReales("").enviar("app_codigo", {"celular": "987654321", "codigo": "123456"}))
        a = AvisosReales("https://n8n.pe/webhook/secreto", "clave")
        assert a.cliente.headers["X-Aduana-Clave"] == "clave"
        a.cliente = httpx.AsyncClient(transport=httpx.MockTransport(lambda _r: httpx.Response(500)))
        correr(a.enviar("app_codigo", {"celular": "987654321", "codigo": "123456"}))
    finally:
        logger.remove(h)
    todo = "".join(salida)
    assert "app_codigo" in todo and not any(x in todo for x in ("123456", "987654321", "secreto"))


def test_cada_campo_de_la_ficha_tiene_su_columna():
    """La base rechaza la ficha entera si le falta una sola columna, y ahí se perdería todo cambio del cliente."""
    from dataclasses import fields
    from pathlib import Path
    sql = "\n".join(p.read_text(encoding="utf-8") for p in
                    sorted((Path(__file__).parents[2] / "supabase").glob("*_secretaria*.sql")))
    trozos = [t.split(";")[0] for t in sql.split("public.secretaria_clientes")[1:]]
    faltan = [f.name for f in fields(Ficha) if not any(re.search(rf"\b{f.name}\s+(text|jsonb|int|boolean|numeric)", t)
                                                       for t in trozos)]
    assert not faltan, f"agregue estas columnas en un SQL nuevo: {faltan}"


# ---------- contra Postgres de verdad ----------
@pytest.mark.skipif(not os.getenv("POSTGREST_URL"), reason="sin base de prueba (POSTGREST_URL)")
def test_base_real(clave):
    """003 + 007 + 008 + 011 + 012 + 014 + 013 con el cifrado: guardar, leer, sesiones, borrar cuenta y borrado automático."""
    url = os.environ["POSTGREST_URL"]
    lib = LibretaSupabase("http://x", os.environ["POSTGREST_JWT"])
    lib.base = url

    async def flujo():
        crudo = httpx.AsyncClient(base_url=url, headers=dict(lib.c.headers))
        hoy = datetime.now(LIMA)
        for cid in ("real-1", "real-2"):          # restos de una corrida que falló
            await lib.borrar_cliente(cid)
        for cid, cel, dni in (("real-1", "987654321", "41234567"), ("real-2", "912345678", "49999999")):
            await lib.guardar_ficha(ficha(cid, cel, dni=dni, clave_jefe="girasol", contactos={"Ana Ríos": "955"},
                                          referido_por="real-1" if cid == "real-2" else ""))
            await lib.crear_recado(Recado("", cid, "Ana Ríos", "ñ" * 500))
            await lib.guardar_cita(Cita(cid, hoy, hoy + timedelta(minutes=30), "Ana Ríos", "955", "control"))
            await lib.crear_tarea(Tarea(cid, "llamar a Ana", hoy.date(), "Ana Ríos"))
            for dias in (0, 200):
                await lib.registrar_llamada(LlamadaDia(cid, hoy - timedelta(days=dias), "955", "secretaria", "Ana", "dolor"))
            await lib.sumar_segundos(cid, 30)
            assert await lib.registrar_pago(cid, "vip_75", 75.9, hoy, [], f"op-{cid}-{hoy.timestamp()}")
        f = await lib.ficha_por_dni("41234567")
        assert f.cliente_id == "real-1" and f.contactos == {"Ana Ríos": "955"} and f.clave_jefe == "girasol"
        await lib.guardar_ficha(f)                                             # guardar dos veces no duplica el cifrado
        assert (await lib.ficha("real-1")).dni == "41234567"
        rec = (await lib.recados_por_nombre("real-1", "Ana Ríos"))[0]
        assert rec.texto == "ñ" * 500 and (await lib.marcar_entregado(rec.id)).texto == rec.texto
        assert (await lib.citas_entre("real-1", hoy, hoy + timedelta(hours=1)))[0].motivo == "control"
        assert (await lib.tareas_entre("real-1", hoy.date(), hoy.date()))[0].contacto == "Ana Ríos"
        for t in ("clientes", "recados", "citas", "tareas", "llamadas"):
            texto = (await crudo.get(f"/secretaria_{t}")).text
            assert not any(x in texto for x in ("Ana", "ñññ", "41234567", "girasol", "dolor", "control")), t

        acc = Accesos("p")
        b = BuscadorDeSesiones(acc, lib)
        llave, s = acc.entrar("987654321", acc.pedir_codigo("987654321", "real-1"), "Samsung")
        await b.guardar(llave, s)
        tras_reinicio = BuscadorDeSesiones(Accesos("p"), lib)
        assert (await tras_reinicio.buscar(llave)).cliente_id == "real-1" and await tras_reinicio.buscar("otra") is None
        assert llave not in (await crudo.get("/secretaria_sesiones")).text
        assert len(await tras_reinicio.listar("real-1")) == 1
        await lib.guardar_sesion_app("f" * 64, Sesion("real-1", "9", "", hoy - timedelta(days=1)))
        assert await lib.sesion_app("f" * 64) is None                          # vencida

        await lib.limpiar(30, 180, 90)
        assert len(await lib.llamadas_desde("real-1", hoy - timedelta(days=999))) == 1

        assert await lib.borrar_cliente("real-1") is True and await lib.borrar_cliente("real-1") is False
        assert await tras_reinicio.buscar(llave) is None and await lib.baja_de_dni("41234567")
        for t in ("clientes", "recados", "citas", "tareas", "llamadas", "uso", "sesiones"):
            filas = (await crudo.get(f"/secretaria_{t}")).json()
            assert {x["cliente_id"] for x in filas} <= {"real-2"}, t
        assert (await lib.ficha("real-2")).referido_por == ""
        pagos = (await crudo.get(f"/secretaria_pagos?order=id&operacion=like.*{hoy.timestamp()}")).json()
        assert pagos[0]["cliente_id"].startswith("baja-") and pagos[1]["cliente_id"] == "real-2"
        anon = httpx.AsyncClient(base_url=url)
        for ruta in ("/secretaria_clientes", "/secretaria_sesiones", "/secretaria_bajas", "/secretaria_pagos"):
            assert (await anon.get(ruta)).status_code in (401, 403), ruta
        for f_ in ("secretaria_borrar_cliente", "secretaria_limpiar"):
            assert (await anon.post(f"/rpc/{f_}", json={})).status_code in (401, 403, 404), f_
        assert (await anon.post("/rpc/secretaria_borrar_cliente", json={"p_cliente": "real-2"})).status_code in (401, 403)

        f2 = await lib.ficha("real-2")             # se va en sus 7 días: la devolución sobrevive a la cuenta
        fin = hoy + timedelta(days=5)
        f2.plan, f2.garantia_hasta, f2.garantia_monto = "vip_75", fin.isoformat(), 75.9
        f2.pagado_hasta = fin.date().isoformat()
        f2.dni, f2.inscripcion, f2.activada = "49999999", hoy.isoformat(), hoy.isoformat()
        await lib.guardar_ficha(f2)
        assert await cuenta.borrar(lib, Accesos(), {"avisos": Avisos()}, "real-2") == 75.9
        debe = [d for d in await lib.devoluciones_de_bajas() if d["celular"] == "912345678"]
        assert [d["monto"] for d in debe] == [75.9] and await lib.ficha("real-2") is None
        assert (await lib.baja_devuelta(debe[0]["cliente_id"], "op1"))["celular"] == "912345678"
        assert await lib.baja_devuelta(debe[0]["cliente_id"], "op1") is None
        assert await lib.baja_de_dni("49999999") == {"inscripcion": hoy.isoformat(), "activada": hoy.isoformat(), "venta": 0}
        caja = (await crudo.get(f"/secretaria_pagos?cliente_id=eq.{debe[0]['cliente_id']}&plan=eq.devolucion")).json()
        assert [float(p["monto"]) for p in caja] == [-75.9]
        assert "912345678" not in (await crudo.get("/secretaria_bajas")).text
        await lib.guardar_ficha(ficha("real-1", plan="por_pagar", sin_servicio_desde="2026-01-01",
                                      borrado_avisado="2026-01-02"))
        assert await cuenta.borrar_abandonadas(lib, Accesos(), {"avisos": Avisos()}, hoy) == 1
    correr(flujo())


# ---------- borrar la cuenta con dinero de por medio, y a quien ya no tiene servicio ----------
def en_garantia(cid="medico-1", movil="987654321"):
    fin = datetime.now(LIMA) + timedelta(days=5)
    return ficha(cid, movil, dni="41234567", plan="vip_75", garantia_hasta=fin.isoformat(), garantia_monto=75.9,
                 pagado_hasta=(fin.date() + timedelta(days=30)).isoformat(), activada=datetime.now(LIMA).isoformat())


def test_borrar_en_los_siete_dias_no_pierde_la_devolucion(app):
    from secretaria.api import crear_router
    cli, lib, avisos, estado, entrar, _ = app
    cli.app.include_router(crear_router(estado, lambda t: None, lambda r: None))
    lib.fichas["medico-1"] = en_garantia()
    assert cli.post("/app/borrar-cuenta", json={}, headers=entrar()).status_code == 200
    assert "medico-1" not in lib.fichas and "S/75,90" in avisos.enviados[-1][1]["texto"]
    assert any(e == "secretaria_baja" and "987654321" in d["texto"] for e, d in avisos.enviados)   # la empresa se entera
    debe = cli.get("/secretaria/devoluciones").json()
    assert [(d["celular"], d["monto"]) for d in debe] == [("987654321", 75.9)]
    ruta = f"/secretaria/devoluciones/{debe[0]['cliente_id']}/hecha"
    assert cli.post(ruta).json()["monto"] == 75.9
    assert avisos.enviados[-1][1]["celular"] == "987654321"
    assert cli.post(ruta).status_code == 409 and cli.get("/secretaria/devoluciones").json() == []


def test_quien_borra_y_vuelve_no_paga_otra_inscripcion(app):
    from secretaria.api import crear_router
    from secretaria.comisiones import Vendedor
    cli, lib, avisos, estado, entrar, _ = app
    cli.app.include_router(crear_router(estado, lambda t: None, lambda r: None))
    correr(lib.guardar_vendedor(Vendedor("ANA01", "Ana Paz", "911111111")))
    alta = {"cliente_id": "c-1", "nombre": "Luis Soto", "movil": "955555555", "negocio": "Consultorio", "dni": "45555555", "plan": "por_pagar",
            "vendedor": "ANA01", "acepto_terminos": True}

    def registrar_pagar_y_activar(monto, op):
        r = cli.post("/secretaria/fichas", json=alta)
        assert r.status_code == 200, r.text
        r = cli.post("/secretaria/pagos", json={"cliente_id": "c-1", "plan": "vip_75", "monto": monto, "operacion": op})
        assert r.status_code == 200, r.text
        codigo = next(d["codigo"] for e, d in reversed(avisos.enviados) if e == "secretaria_codigo_activacion")
        assert correr(activacion.activar(lib, avisos, lib.fichas["c-1"], codigo, datetime.now(LIMA)))

    mes = cobro.PLANES["vip_75"]["precio"]
    registrar_pagar_y_activar(mes + 50, "op-a")
    assert sum(m.monto for m in lib.movimientos) == 40
    assert correr(cuenta.borrar(lib, Accesos(), estado, "c-1")) == mes and not lib.movimientos
    baja = cli.get("/secretaria/devoluciones").json()[0]["cliente_id"]
    assert cli.post(f"/secretaria/devoluciones/{baja}/hecha").status_code == 200
    assert round(sum(p[2] for p in lib.pagos), 2) == 50                 # en caja queda la activación asistida
    registrar_pagar_y_activar(mes, "op-b")                              # vuelve: solo su mes
    assert not activacion.en_garantia(lib.fichas["c-1"], datetime.now(LIMA))
    assert sum(m.monto for m in lib.movimientos) == 40                  # y su vendedor gana la venta, una sola vez


def test_si_no_se_anota_la_devolucion_no_se_borra(app, monkeypatch):
    cli, lib, _, _, entrar, _ = app
    lib.fichas["medico-1"] = en_garantia()
    a = entrar()

    async def no_guarda(_f):          # la base falló sin avisar
        lib.fichas["medico-1"] = en_garantia()
    monkeypatch.setattr(lib, "guardar_ficha", no_guarda)
    assert cli.post("/app/borrar-cuenta", json={}, headers=a).status_code == 503 and "medico-1" in lib.fichas


def test_sin_servicio_se_avisa_y_a_los_30_dias_se_borra():
    hoy = datetime.now(LIMA)
    ayer, lejos = ((hoy + timedelta(days=d)).date().isoformat() for d in (-1, 400))
    lib = LibretaMemoria([
        ficha("vencido", plan="vip_75", pagado_hasta=ayer), ficha("activo", plan="vip_75", pagado_hasta=lejos),
        ficha("nunca-pago", plan="por_pagar"), ficha("sin-fecha", plan="vip_75"),
        ficha("por-activar", plan="por_pagar", por_activar={"plan": "vip_75", "monto": 75.9}),
        ficha("se-le-debe", plan="por_pagar", desafiliacion={"devolucion": 75.9, "devuelto": ""}),
        ficha("vuelve", plan="vip_75", pagado_hasta=ayer)])
    avisos, vistos = Avisos(), {}
    estado = {"avisos": avisos}
    for dia in range(31):
        if dia == 25:
            lib.fichas["vuelve"].pagado_hasta = lejos
        antes = set(lib.fichas)
        correr(cuenta.borrar_abandonadas(lib, Accesos(), estado, hoy + timedelta(days=dia)))
        vistos.update({c: dia for c in antes - set(lib.fichas)})
    assert vistos == {"vencido": 29, "nunca-pago": 29}
    assert sorted(d["cliente_id"] for _, d in avisos.enviados) == ["nunca-pago", "vencido", "vuelve"]
    assert lib.fichas["vuelve"].sin_servicio_desde == lib.fichas["vuelve"].borrado_avisado == ""


def test_apagado_un_mes_no_borra_sin_avisar_antes():
    """El servidor estuvo apagado: aunque ya pasaron 90 días, primero avisa."""
    hoy = datetime.now(LIMA)
    lib = LibretaMemoria([ficha(plan="por_pagar", sin_servicio_desde=(hoy - timedelta(days=90)).date().isoformat())])
    estado = {"avisos": Avisos()}
    correr(cuenta.borrar_abandonadas(lib, Accesos(), estado, hoy))
    assert lib.fichas and estado["avisos"].enviados[0][0] == "secretaria_por_borrar"


def test_borrar_se_lleva_su_saludo_y_la_copia_del_buzon(monkeypatch, tmp_path):
    from secretaria import buzon
    monkeypatch.setattr(retencion, "CARPETA_BUZON", str(tmp_path / "b"))
    monkeypatch.setattr(buzon, "CARPETA_SALUDOS", str(tmp_path / "s"))
    for r in ("b/medico-1-955-1.ogg", "s/medico-1-0123456789.wav", "s/medico-1-b-0123456789.wav"):
        (tmp_path / r).parent.mkdir(exist_ok=True)
        (tmp_path / r).write_bytes(b"x")
    assert retencion.borrar_audios_de("medico-1") == 2
    assert [x.name for x in tmp_path.rglob("*.*")] == ["medico-1-b-0123456789.wav"]


def test_tope_de_timbrazos_de_emergencia(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from secretaria import marcador
    monkeypatch.setattr(marcador, "CARPETA_FRASES", str(tmp_path / "f"))
    monkeypatch.setattr(marcador, "CARPETA_SALIENTES", str(tmp_path / "o"))
    monkeypatch.setattr(marcador, "CARPETA_TMP", str(tmp_path / "t"))
    monkeypatch.setattr(marcador, "_EMERGENCIAS", {})

    async def voz(*_):
        return True
    m = marcador.Marcador(sintetizar_fn=voz, troncal=True, prueba="")
    e = SimpleNamespace(evento="secretaria_timbrazo", para="987654321", datos={"cliente_id": "c", "emergencia": True})
    hechas = [bool(correr(m.marcar(e))) for _ in range(8)]
    assert hechas == [True] * marcador.EMERGENCIAS_HORA + [False] * 2


def test_activar_guarda_la_sesion_para_despues_de_un_reinicio(clave):
    """Al reiniciar se olvida la memoria: la sesión abierta con el código de activación debe seguir en la base."""
    from secretaria import activacion, app_activacion
    lib, accesos, guardadas = LibretaMemoria([ficha(plan="por_pagar")]), Accesos(), {}

    async def guardar(h, s):
        guardadas[h] = s

    async def leer(h):
        return guardadas.get(h)
    lib.guardar_sesion_app, lib.sesion_app = guardar, leer
    estado = {"libreta": lib, "avisos": Avisos(), "accesos": accesos}
    api = FastAPI()
    api.include_router(app_activacion.crear_router(estado))
    cli = TestClient(api)
    f = lib.fichas["medico-1"]
    f.por_activar = {"plan": "vip_75", "monto": 75.9}
    codigo = correr(activacion.enviar_codigo(lib, estado["avisos"], f))
    r = cli.post("/app/activar", json={"celular": f.movil, "codigo": codigo, "equipo": "x", "acepto": True})
    accesos._sesiones.clear()
    h = {"Authorization": f"Bearer {r.json()['llave']}"}
    assert cli.post("/app/desafiliar", json={"confirmo": True}, headers=h).json()["devolucion"] == 75.9


def test_los_dos_negocios_no_se_mezclan():
    """Héctor 25-dic: son dos aplicaciones distintas. Cada una con su dominio, su paquete y su base."""
    raiz = Path(__file__).resolve().parents[2]
    caddy = (raiz / "servidor/Caddyfile").read_text(encoding="utf-8")
    aduana, secretaria = caddy.split("# ---------- Aduana IA ----------")[1].split("# ---------- Secretaria VIP ----------")
    assert "/app/*" not in aduana and "/vender " not in aduana and "/secretaria" not in aduana
    assert not any(r in secretaria for r in ("/plan", "/bromas", "/ventas", "/vendedor", "/panel", "/ajustes"))
    ajena = {"android/secretaria/src/main": r"aduana|abuelit|chacota|trole", "ios/Secretaria": r"aduana|abuelit|chacota|trole",
             "servidor/public": r"aduana|abuelit|chacota|trole", "android/app/src/main": r"secretaria ?vip|secretariavip",
             "ios/Aduana": r"secretaria ?vip|secretariavip", "servidor/ventas_web": r"secretaria ?vip|secretariavip",
             "servidor/legal": r"secretaria ?vip|secretariavip"}
    for carpeta, marca in ajena.items():
        textos = [a for a in (raiz / carpeta).rglob("*") if a.suffix in (".kt", ".xml", ".swift", ".html", ".plist")]
        assert textos, carpeta
        assert not [a.name for a in textos if re.search(marca, a.read_text(encoding="utf-8"), re.I)], carpeta
    gradle = (raiz / "android/secretaria/build.gradle.kts").read_text(encoding="utf-8")
    assert "https://secretaria." in gradle and "aduana" not in gradle.lower()
    main = (raiz / "servidor/app/main.py").read_text(encoding="utf-8")
    assert "crear_libreta(config.secretaria_supabase_url, config.secretaria_supabase_key" in main
