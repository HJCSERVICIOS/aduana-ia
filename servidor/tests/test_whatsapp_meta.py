"""WhatsApp real de la Secretaria por Meta (Héctor 25-dic: «el cliente necesita recibir el resumen y la alerta
por WhatsApp»). Meta se reemplaza por un falso que anota cada pedido; el resto es el código de verdad."""

import asyncio
import base64
import hashlib
import hmac
import json
from datetime import datetime, timedelta

import httpx
from fastapi import FastAPI

from secretaria import api as api_secretaria
from secretaria import salida
from secretaria.libreta import LIMA, LibretaMemoria
from secretaria.modelos import Ficha
from secretaria.whatsapp_meta import Puente, WhatsAppMeta, a_wa, firma_valida, plano

SECRETO = "secreto-de-prueba"


def ficha(**kw):
    base = dict(cliente_id="doc-1", negocio="Consultorio", profesional="el doctor Pérez", nombre="Juan Pérez",
                movil="987654321", plan="vip_59", configurada=True)
    return Ficha(**{**base, **kw})


class MetaFalsa:
    def __init__(self):
        self.pedidos: list[httpx.Request] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.pedidos.append(req)
        if req.url.path.endswith("/messages"):
            return httpx.Response(200, json={"messages": [{"id": "wamid.1"}]})
        if req.url.path.endswith("/media"):
            return httpx.Response(200, json={"id": f"media-{len(self.pedidos)}"})
        if req.url.host == "lookaside.fbsbx.com":
            return httpx.Response(200, content=b"OggS-audio", headers={"content-type": "audio/ogg"})
        return httpx.Response(200, json={"url": "https://lookaside.fbsbx.com/x", "mime_type": "audio/ogg; codecs=opus"})

    def mensajes(self) -> list[dict]:
        return [json.loads(r.content) for r in self.pedidos if r.url.path.endswith("/messages")]


def armar_todo(fichas):
    falsa = MetaFalsa()
    meta = WhatsAppMeta("tok", "PHONE1", SECRETO, "secretaria_aviso", "secretaria_recado",
                        http=httpx.AsyncClient(transport=httpx.MockTransport(falsa)))
    lib = LibretaMemoria(fichas)

    class SinAvisos:
        async def enviar(self, evento, datos):
            pass

    estado = {"libreta": lib, "avisos": SinAvisos()}
    app = FastAPI()
    app.include_router(api_secretaria.crear_router(estado, lambda _t: None, lambda: None))
    interno = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://interno")
    puente = Puente(meta, lib, interno)
    estado["whatsapp"] = puente
    return falsa, puente, lib, app


def test_reglas_de_destino():
    f = ficha(modo_aviso="inmediato")
    e = salida.armar("secretaria_resumen", {"cliente_id": "doc-1", "nombre": "Carmen", "duracion_s": 70,
                                            "mensajes": [{"mensaje": "que la llame"}]}, f)
    assert e[0].rol == "jefe" and e[0].para == "987654321" and "Carmen" in e[0].texto and "que la llame" in e[0].texto
    f.modo_aviso = "resumen"   # pidió «resumen de la noche»: la llamada no le llega al instante
    assert salida.armar("secretaria_resumen", {"cliente_id": "doc-1"}, f)[0].rol == "interno"
    e = salida.armar("secretaria_cita", {"cliente_id": "doc-1", "inicio": "2026-12-28T10:00:00-05:00",
                                         "nombre": "Rosa", "celular": "944111222", "motivo": "control"}, f)
    assert e[0].rol == "jefe" and e[0].para == "987654321" and "28/12 a las 10:00" in e[0].texto   # no a Rosa
    e = salida.armar("secretaria_aviso_whatsapp", {"cliente_id": "doc-1", "numero": "944111222", "texto": "Hola"}, f)
    assert e[0].rol == "tercero" and e[0].para == "944111222" and e[0].plantilla
    assert [x.rol for x in salida.armar("secretaria_emergencia", {"cliente_id": "doc-1", "timbrar": True,
                                                                  "motivo": "choque"}, f)] == ["central", "jefe"]
    assert salida.armar("secretaria_timbrazo", {"cliente_id": "doc-1", "n": 1}, f)[0].rol == "central"
    assert salida.armar("secretaria_devolver_llamada", {"numero": "944111222", "dice": "x"}, f)[0].para == "944111222"
    assert [x.rol for x in salida.armar("secretaria_comision", {"celular": "955", "texto": "S/10"}, None)] == \
        ["vendedor", "admin"]
    assert salida.armar("secretaria_vendedores_por_pagar", {"texto": "x"}, None)[0].rol == "admin"


def test_plantilla_sin_saltos_y_numero_peruano():
    assert a_wa("987 654 321") == "51987654321" and a_wa("+51 987654321") == "51987654321"
    assert "\n" not in plano("Hola\n\n• uno\n• dos") and plano("") == "-"


def test_dentro_de_24_horas_va_libre_con_foto_y_botones():
    f = ficha(ultimo_mensaje=(datetime.now(LIMA) - timedelta(hours=2)).isoformat())
    falsa, puente, lib, _ = armar_todo([f])
    asyncio.run(puente.al_aviso("secretaria_tarjeta_ordenes", {
        "cliente_id": "doc-1", "texto": "¿Me da sus órdenes?", "imagen": "/secretaria/ordenes/doc-1/tarjeta.png",
        "botones": ["Sí", "No"]}))
    m = falsa.mensajes()
    assert [x["type"] for x in m] == ["image", "interactive"]
    assert all(x["to"] == "51987654321" for x in m)
    assert [b["reply"]["title"] for b in m[1]["interactive"]["action"]["buttons"]] == ["Sí", "No"]
    assert any(r.url.path.endswith("/media") for r in falsa.pedidos)   # la tarjeta se subió a Meta


def test_fuera_de_24_horas_va_con_plantilla():
    f = ficha(ultimo_mensaje=(datetime.now(LIMA) - timedelta(hours=30)).isoformat())
    falsa, puente, _, _ = armar_todo([f])
    asyncio.run(puente.al_aviso("secretaria_urgente", {"cliente_id": "doc-1", "texto": "🚨 URGENTE\nLlamó Carmen"}))
    m = falsa.mensajes()
    assert m[0]["type"] == "template" and m[0]["template"]["name"] == "secretaria_aviso"
    assert m[0]["template"]["components"][0]["parameters"][1]["text"] == "🚨 URGENTE · Llamó Carmen"
    asyncio.run(puente.al_aviso("secretaria_aviso_whatsapp", {"cliente_id": "doc-1", "numero": "944111222",
                                                               "texto": "De parte del doctor", "plantilla": True}))
    m = falsa.mensajes()[-1]
    assert m["to"] == "51944111222" and m["template"]["name"] == "secretaria_recado"
    assert m["template"]["components"][0]["parameters"][0]["text"] == "el doctor Pérez"


def test_timbrazo_no_es_whatsapp_va_a_la_central():
    falsa, puente, _, _ = armar_todo([ficha()])
    marcados = []

    async def central(e):
        marcados.append(e)
    puente.central = central
    asyncio.run(puente.al_aviso("secretaria_timbrazo", {"cliente_id": "doc-1", "celular": "987654321", "n": 1}))
    assert falsa.mensajes() == [] and marcados[0].para == "987654321"


def _webhook(de: str, mensaje: dict, phone="PHONE1", mid="wamid.A") -> dict:
    return {"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": phone},
                                              "messages": [{"id": mid, "from": de, **mensaje}]}}]}]}


def _firmado(cuerpo: dict, secreto=SECRETO) -> dict:
    crudo = json.dumps(cuerpo).encode()
    firma = "sha256=" + hmac.new(secreto.encode(), crudo, hashlib.sha256).hexdigest()
    return {"crudo_b64": base64.b64encode(crudo).decode(), "firma": firma}


def test_mensaje_del_jefe_entra_y_se_contesta_a_su_numero(monkeypatch):
    monkeypatch.setenv("META_APP_SECRET", SECRETO)
    falsa, puente, lib, app = armar_todo([ficha()])

    async def correr():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://x") as c:
            malo = await c.post("/secretaria/meta", json=_firmado(_webhook("51987654321", {}), "otro-secreto"))
            assert malo.status_code == 401          # sin la firma de Meta nadie se hace pasar por el jefe
            cuerpo = _webhook("51987654321", {"type": "text", "text": {"body": "¿llamó alguien?"}})
            r = await c.post("/secretaria/meta", json=_firmado(cuerpo))
            assert r.status_code == 200
            await c.post("/secretaria/meta", json=_firmado(cuerpo))   # Meta reintenta: no se contesta dos veces
        for _ in range(200):
            if falsa.mensajes():
                break
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.2)
    asyncio.run(correr())
    m = falsa.mensajes()
    assert len(m) == 1 and m[0]["to"] == "51987654321" and m[0]["type"] == "text" and m[0]["text"]["body"]
    assert lib.fichas["doc-1"].ultimo_mensaje   # abrió su ventana de 24 h


def test_otro_numero_de_meta_se_ignora_y_un_desconocido_no_es_el_jefe():
    falsa, puente, lib, _ = armar_todo([ficha()])
    asyncio.run(puente.recibir(_webhook("51987654321", {"type": "text", "text": {"body": "hola"}}, phone="ADUANA")))
    assert falsa.mensajes() == []
    rol, f = asyncio.run(puente._quien("51911222333"))
    assert rol == "nuevo" and f is None
    assert asyncio.run(puente._quien("51987654321"))[0] == "jefe"


def test_nota_de_voz_del_jefe_se_baja_de_meta_y_va_a_nota_voz():
    falsa, puente, lib, _ = armar_todo([ficha()])
    asyncio.run(puente.recibir(_webhook("51987654321", {"type": "audio", "audio": {"id": "AUD1"}})))
    assert any("AUD1" in str(r.url) for r in falsa.pedidos)         # pidió la nota de voz a Meta
    assert any(r.url.host == "lookaside.fbsbx.com" and r.headers["authorization"] == "Bearer tok"
               for r in falsa.pedidos)                              # la bajó con su token
    assert falsa.mensajes() and falsa.mensajes()[-1]["to"] == "51987654321"   # y le contestó


def test_firma():
    assert firma_valida("k", b"abc", "sha256=" + hmac.new(b"k", b"abc", hashlib.sha256).hexdigest())
    assert not firma_valida("", b"abc", "sha256=x") and not firma_valida("k", b"abc", "")


def test_quien_prueba_la_demo_o_esta_pagando_recibe_texto_libre_si_acaba_de_escribir():
    """Un desconocido que escribe entra por /nuevo/whatsapp; lo que sigue le llega sin plantilla."""
    falsa, puente, _, _ = armar_todo([])
    aviso = lambda: asyncio.run(puente.al_aviso("secretaria_demo", {"celular": "944555666", "texto": "📞 Lo llamó Rosa"}))
    aviso()
    assert falsa.mensajes()[-1]["type"] == "template"      # solo llamó: Meta exige plantilla
    entrante = {"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "PHONE1"}, "messages": [
        {"id": "w1", "from": "51944555666", "type": "text", "text": {"body": "hola"}}]}}]}]}
    assert asyncio.run(puente.recibir(entrante)) == 1
    assert "Secretaria VIP" in falsa.mensajes()[-1]["text"]["body"] and falsa.mensajes()[-1]["to"] == "51944555666"
    aviso()
    assert falsa.mensajes()[-1]["type"] == "text" and "Rosa" in falsa.mensajes()[-1]["text"]["body"]


def test_bienvenida_resumen_y_cobro_usan_su_plantilla_con_variables():
    f = ficha(plan="vip_59", pagado_hasta=(datetime.now(LIMA).date() + timedelta(days=3)).isoformat())
    falsa, puente, _, _ = armar_todo([f])   # nunca escribió: todo va con plantilla

    async def png(_ruta):
        return b"PNG"
    puente.bajar_ruta = png
    asyncio.run(puente.al_aviso("secretaria_bienvenida", {"cliente_id": "doc-1", "texto": "hola",
                                                           "imagen": "/secretaria/bienvenida/doc-1.png"}))
    asyncio.run(puente.al_aviso("secretaria_resumen_diario", {"cliente_id": "doc-1", "texto": "hoy..."}))
    asyncio.run(puente.al_aviso("secretaria_cobro", {"cliente_id": "doc-1", "texto": "pague", "monto": 59.9,
                                                      "vence": f.pagado_hasta,
                                                      "imagen": "/secretaria/cobro/doc-1/tarjeta.png"}))
    m = falsa.mensajes()
    assert [x["template"]["name"] for x in m] == ["secretaria_bienvenida", "secretaria_resumen", "secretaria_cobro"]
    var = lambda x: [p["text"] for c in x["template"]["components"] if c["type"] == "body" for p in c["parameters"]]
    assert len(var(m[0])) == 2 and m[0]["template"]["components"][0]["type"] == "header"
    assert len(var(m[1])) == 5 and var(m[1])[2:] == ["0", "0", "0"] and " de " in var(m[1])[1]
    assert var(m[2])[1:] == ["mensual", datetime.fromisoformat(f.pagado_hasta).strftime("%d/%m/%Y"), "59.90"]
    assert m[2]["template"]["components"][0]["type"] == "header"     # la tarjeta del Yape va de cabecera


def test_cobro_vencido_va_como_aviso_y_boton_ver_detalle():
    f = ficha(plan="vip_59", pagado_hasta="2026-01-01")
    falsa, puente, _, _ = armar_todo([f])
    asyncio.run(puente.al_aviso("secretaria_cobro", {"cliente_id": "doc-1", "texto": "venció", "vence": "2026-01-01"}))
    t = falsa.mensajes()[-1]["template"]
    assert t["name"] == "secretaria_aviso" and len(t["components"][0]["parameters"]) == 2
    asyncio.run(puente.recibir(_webhook("51987654321", {"type": "button", "button": {"text": "Ver detalle"}},
                                        mid="wamid.B")))
    assert falsa.mensajes()[-1]["type"] == "text"   # contestó (abrió las 24 h)
