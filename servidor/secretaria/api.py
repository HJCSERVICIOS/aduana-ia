"""Rutas HTTP de la Secretaria VIP (se suman a la API de Aduana, mismo puerto 8080).

- /secretaria/whatsapp : n8n reenvía aquí lo que el profesional escribe por WhatsApp.
- /secretaria/recados  : la app o un panel crean, listan y borran recados.
- /secretaria/fichas   : alta y cambios de la ficha del cliente (lo usa el vendedor).
- /secretaria/movil    : solo Asterisk (local), para transferir al profesional.
"""

from __future__ import annotations

import asyncio
import hmac
import re

from dataclasses import asdict
from datetime import datetime, timedelta

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel

from app.almacen import normalizar
from app.config import config

from . import activacion, asistente, aviso_voz, bienvenida, cobro, comisiones, legal, minutos, tratamiento, voz, yape
from .pagos import PagoRepetido, aplicar_pago
from .libreta import LIMA, mismo_nombre, nombre_completo
from .ordenes import aplicar
from .resumen import agenda_de_hoy, cuenta_de_minutos, resumen_del_dia
from .modelos import INSCRIPCION, PLAN_POR_DEFECTO, PLANES, RECARGAS, Ficha, Recado
from .whatsapp import interpretar

MAX_TEXTO = 500
MAX_CAPTURAS_DIA = 6   # capturas de Yape por celular en 24 h
ESPERA_ALTA = timedelta(hours=1)     # lo que espera un alta a que confirmen que se aceptaron los documentos
NO_ES_YAPE = "No pude leer el Yape en esa imagen. ¿Me la manda de nuevo, completa?"
MAX_AUDIO = 3 * 1024 * 1024  # una nota de voz de WhatsApp de ~3 minutos
TIPOS_AUDIO = ("audio/ogg", "audio/mpeg", "audio/mp4", "audio/wav", "audio/aac", "audio/amr")


class NuevoRecado(BaseModel):
    cliente_id: str
    para_nombre: str
    texto: str
    para_numero: str = ""
    clave: str = ""
    vence: datetime | None = None

class Mensaje(BaseModel):
    cliente_id: str
    texto: str


class Recarga(BaseModel):
    cliente_id: str
    paquete: str
    operacion: str = ""   # n.º de operación del Yape: obligatorio, para no sumar dos veces el mismo pago


class NuevoVendedor(BaseModel):
    codigo: str
    nombre: str
    celular: str = ""
    trato: str = ""


class OrdenVoz(BaseModel):
    cliente_id: str
    texto: str   # la nota de voz del jefe ya pasada a texto


class MensajeVendedor(BaseModel):
    celular: str
    texto: str


class AvisoYape(BaseModel):
    """Lo que reenvía la app "Notification Forwarder" del celular de cobro (o n8n con 'texto')."""
    model_config = {"extra": "ignore", "populate_by_name": True}
    texto: str = ""   # "Juan Guevara te envió un pago por S/ 75.90"
    title: str = ""
    notification_title: str = ""
    text: str = ""
    notification_text: str = ""
    bigText: str = ""
    message: str = ""
    package: str = ""
    packageName: str = ""
    timestamp_ms: int = 0
    postTime: int = 0

    def todo(self) -> tuple[str, str, str]:
        titulo = self.notification_title or self.title
        cuerpo = self.texto or self.notification_text or self.bigText or self.text or self.message
        return titulo, cuerpo, self.package or self.packageName


class Pago(BaseModel):
    cliente_id: str = ""  # si no se sabe, se busca por el celular del Yape o el nombre
    yape_celular: str = ""
    yape_nombre: str = ""
    monto: float          # lo que pagó por Yape, con IGV
    plan: str = ""        # su plan VIP, o vacío si es una recarga
    recarga: str = ""     # "30" | "60"
    operacion: str = ""   # número de operación de Yape (para no contar dos veces el mismo pago)


class _SinAvisos:
    async def enviar(self, evento: str, datos: dict):
        pass


# Lo único que se acepta al dar de alta una ficha por la API (lista blanca contra «mass assignment»).
# Plan VIP, fechas de pago o de prueba, minutos, referidos... los pone SOLO el servidor.
CAMPOS_ALTA = {"cliente_id", "negocio", "profesional", "saludo", "rubro", "profesion", "nombre", "tratamiento",
               "genero", "asistente", "nombre_asistente", "especialidad", "movil", "horario", "minutos_por_cita", "direccion",
               "datos_utiles", "preguntas", "web", "transferir", "vendedor", "dni", "plan",
               "modo_aviso", "configurada"}


def _google_ofrecer(ficha: Ficha) -> bool:
    from . import google_calendar
    return google_calendar.disponible() and not ficha.google_token


def crear_router(estado: dict, autorizar, solo_local) -> APIRouter:
    """estado["libreta"] la pone main.py al arrancar."""
    r = APIRouter(prefix="/secretaria")
    # Un solo pago a la vez: dos avisos de Yape o dos confirmaciones en paralelo no pueden activar
    # el mismo pago dos veces (ataque de «race condition»). La API corre en un solo proceso.
    candado_pagos = estado.setdefault("candado_pagos", asyncio.Lock())

    def estado_lib():
        return estado.get("libreta")

    def libreta():
        if estado.get("libreta") is None:
            raise HTTPException(503, "Secretaria apagada")
        return estado["libreta"]

    def avisos():
        return estado.get("avisos") or _SinAvisos()

    async def ficha_o_404(cliente_id: str) -> Ficha:
        f = await libreta().ficha(cliente_id)
        if not f:
            raise HTTPException(404, "Cliente sin ficha de Secretaria")
        return f

    async def _activa_o_403(cliente_id: str) -> Ficha:
        f = await ficha_o_404(cliente_id)
        if activacion.por_pagar(f):
            raise HTTPException(403, "Su Secretaria VIP no está activa")
        return f

    @r.post("/recados")
    async def crear(c: NuevoRecado, x_token: str | None = Header(default=None)):
        autorizar(x_token)
        await ficha_o_404(c.cliente_id)
        if len(c.texto) > MAX_TEXTO:
            raise HTTPException(400, f"Recado de máximo {MAX_TEXTO} letras")
        rec = await libreta().crear_recado(Recado(id="", **c.model_dump()))
        return {"ok": True, "id": rec.id}

    @r.get("/recados")
    async def listar(cliente_id: str, x_token: str | None = Header(default=None)):
        autorizar(x_token)
        return [asdict(x) for x in await libreta().recados(cliente_id)]

    @r.delete("/recados/{recado_id}")
    async def borrar(recado_id: str, cliente_id: str, x_token: str | None = Header(default=None)):
        autorizar(x_token)
        if not await libreta().borrar_recado(cliente_id, recado_id):
            raise HTTPException(404, "No existe")
        return {"ok": True}

    @r.post("/fichas")
    async def guardar_ficha(f: dict, x_token: str | None = Header(default=None)):
        """Registro: profesión (o ninguna), nombre y cómo quiere que lo llamen."""
        autorizar(x_token)
        if f.get("acepto_terminos") is not True:
            raise HTTPException(400, legal.FALTA_ACEPTAR)
        f = {k: v for k, v in f.items() if k in CAMPOS_ALTA}   # lo demás se ignora (lista blanca)
        if PLANES.get(f.get("plan") or PLAN_POR_DEFECTO, {}).get("precio"):
            raise HTTPException(403, "Un plan pagado se activa solo con un pago confirmado (/secretaria/pagos)")
        await _registrar(f, "panel")
        return {"ok": True}

    async def _registrar(f: dict, acepto: str) -> Ficha:
        """acepto: quién confirmó que el cliente aceptó los documentos legales, y por dónde. Quien llama ya lo comprobó."""
        f = {"profesional": "", **f}
        try:
            ficha = Ficha(**{k: v for k, v in f.items() if k in Ficha.__dataclass_fields__})
            if ficha.nombre:
                tratamiento.aplicar(ficha, tratamiento=ficha.tratamiento or "nombre", profesion=ficha.rubro)
        except (TypeError, ValueError) as e:
            raise HTTPException(400, f"Ficha incompleta o trato inválido: {e}")
        if not ficha.profesional:
            raise HTTPException(400, "Falta el nombre del cliente")
        if ficha.plan not in PLANES:
            raise HTTPException(400, f"Plan desconocido. Opciones: {list(PLANES)}")
        if ficha.vendedor:   # el código que le dio su vendedor (visitador médico, etc.)
            try:
                ficha.vendedor = comisiones.codigo_valido(ficha.vendedor)
            except ValueError as e:
                raise HTTPException(400, str(e))
            v = await libreta().vendedor(ficha.vendedor)
            if not v or not v.activo:
                raise HTTPException(400, "Ese código de vendedor no existe")
        falta_pagar = activacion.por_pagar(ficha)
        if PLANES[ficha.plan].get("prueba"):
            # Un solo registro por persona: nombre + DNI (Héctor 15-dic 8:31).
            ficha.dni = "".join(c for c in ficha.dni if c.isdigit())
            if len(ficha.dni) != 8 or not ficha.nombre:
                raise HTTPException(400, "Para registrarlo hacen falta nombre y DNI (8 números)")
            otro = await libreta().ficha_por_dni(ficha.dni)
            if otro and otro.cliente_id != ficha.cliente_id:
                raise HTTPException(409, "Este DNI ya está registrado con otro celular." if falta_pagar else
                                    "Este DNI ya usó su prueba gratis. Puede pasar directo a VIP.")
            if baja := await libreta().baja_de_dni(ficha.dni):   # borró su cuenta y vuelve
                if not falta_pagar:
                    raise HTTPException(409, "Este DNI ya usó su prueba gratis. Puede pasar directo a VIP.")
                # No paga otra activación asistida ni tiene otros 7 días con devolución.
                ficha.inscripcion, ficha.activada = baja["inscripcion"], baja["activada"]
                if baja["venta"]:
                    ficha.desafiliacion = {"venta": baja["venta"]}
            if not ficha.prueba_desde and not falta_pagar:
                ficha.prueba_desde = datetime.now(LIMA).isoformat()   # 7 días desde el alta
        if await libreta().ficha(ficha.cliente_id) is not None:
            # El alta nunca pisa una ficha existente (así nadie reinicia su prueba ni cambia su plan).
            raise HTTPException(409, "Ese cliente ya existe")
        legal.aceptar(ficha, acepto, datetime.now(LIMA))
        await libreta().guardar_ficha(ficha)
        await avisos().enviar("secretaria_contrato", legal.mensaje_contrato(ficha))
        if not falta_pagar:   # su secretaria y los 3 pasos para empezar (si falta pagar, le llega al activarla)
            await avisos().enviar("secretaria_bienvenida", bienvenida.mensaje(
                ficha, config.secretaria_numero or "", aviso_voz.vocativo(ficha, inicio=False)))
        return ficha

    estado["registrar"] = _registrar     # la usa la página del vendedor (vendedor_app.py)

    def _elegir_plan(ficha: Ficha) -> str:
        opciones = "\n".join(f"• «plan {k[4:]}»: {p['minutos']} min por {minutos.soles(p['precio'])}"
                              for k, p in PLANES.items() if k.startswith("vip_"))
        prueba = "\nTiene 7 días de prueba desde que la active: si no le gusta, se desafilia y le devolvemos su " \
                 "mes (la activación asistida no se devuelve)." if activacion.por_pagar(ficha) and not ficha.activada else ""
        if cobro.debe_inscripcion(ficha):
            prueba = (f"\nCon su primer mes se paga una sola vez la activación asistida de {minutos.soles(INSCRIPCION)}; "
                      "va sumada en el mismo Yape." + prueba)
        return ("¿Qué plan desea? Escríbame uno y le mando su QR de Yape:\n" + opciones
                + f"\n• «ilimitado»: por {minutos.soles(PLANES['ilimitado']['precio'])}" + prueba)

    @r.post("/vendedor/whatsapp")
    async def whatsapp_vendedor(m: MensajeVendedor, x_token: str | None = Header(default=None)):
        """n8n reenvía lo que un VENDEDOR escribe desde su celular: «alta ...», «mi cuenta», «ayuda»."""
        autorizar(x_token)
        from . import vendedor_whatsapp as vw
        cel = normalizar(m.celular)
        v = next((x for x in await libreta().todos_los_vendedores() if x.activo and normalizar(x.celular) == cel), None)
        if not v:
            return {"respuesta": "Este celular no está registrado como vendedor de Secretaria VIP."}
        t = m.texto.strip()
        bajo = t.lower()
        altas = estado.setdefault("_altas", {})       # celular del vendedor → (hora, alta) esperando su «sí»
        hora, a = altas.pop(cel, (None, None))        # cualquier otro mensaje la descarta
        if a and datetime.now(LIMA) - hora <= ESPERA_ALTA and legal.dijo_que_si(t):
            try:
                ficha = await _registrar(vw.ficha_de_alta(a, v.codigo), f"vendedor {v.codigo} por WhatsApp")
            except HTTPException as e:
                return {"respuesta": f"No pude registrarlo: {e.detail}"}
            await avisos().enviar("secretaria_elegir_plan", {"cliente_id": ficha.cliente_id, "celular": ficha.movil,
                                                             "texto": _elegir_plan(ficha)})
            return {"respuesta": f"✅ Listo, registré a {cobro.trato_tarjeta(ficha)}. Ya le mandé los planes a su "
                                 f"WhatsApp ({ficha.movil}): que elija uno, yapee y me mande la captura. Al confirmarse "
                                 "el pago le llega solo su código de activación."}
        if a and re.fullmatch(r"no\b.*", bajo):
            return {"respuesta": f"No registré a {a.nombre}. Cuando haya leído y aceptado los documentos, mándeme el "
                                 "alta otra vez."}
        if a and legal.dijo_que_si(t):
            return {"respuesta": "Pasó mucho rato desde ese pedido. Mándeme el alta otra vez, por favor."}
        if re.match(r"^(alta|registrar|registro)\b", bajo):
            a = vw.leer_alta(t)
            if isinstance(a, str):
                return {"respuesta": a}
            if await libreta().ficha("cli-" + a.celular):
                return {"respuesta": f"El celular {a.celular} ya tiene Secretaria VIP. Si es otro cliente, revise el número."}
            altas[cel] = (datetime.now(LIMA), a)
            return {"respuesta": legal.pregunta_al_vendedor(a.nombre)}
        if "cuenta" in bajo:
            movs = await libreta().movimientos_de(v.codigo)
            c = comisiones.cuenta(movs, v, datetime.now(LIMA).strftime("%Y-%m"), await comisiones.cancelados(libreta(), movs))
            filas = await comisiones.estado_de_clientes(libreta(), v.codigo, datetime.now(LIMA).date())
            return {"respuesta": comisiones.texto_cuenta(c) + "\n\n" + comisiones.texto_estado_clientes(filas)}
        if re.search(r"clientes|cobrar|deben|pagos", bajo):
            filas = await comisiones.estado_de_clientes(libreta(), v.codigo, datetime.now(LIMA).date())
            return {"respuesta": comisiones.texto_estado_clientes(filas)}
        return {"respuesta": vw.AYUDA}

    @r.post("/nuevo/whatsapp")
    async def whatsapp_nuevo(m: MensajeVendedor, x_token: str | None = Header(default=None)):
        """n8n manda aquí lo que escribe un número que no es cliente ni vendedor: el amigo recomendado que
        se registra solo (Héctor 23:37), sin vendedor. «Me la recomendó Juan (R1A2B3)» → pide sus datos →
        «Ana Ríos, arquitecta, 41234567» → elige plan, paga y le llega su código de activación."""
        autorizar(x_token)
        from . import referidos
        from . import vendedor_whatsapp as vw
        cel = normalizar(m.celular)[-9:]
        from .demo_viva import demos
        de_la_demo = await demos.entra_whatsapp(cel, m.texto, avisos())   # está probando la demo del vendedor
        if de_la_demo is not None:
            return {"respuesta": de_la_demo}
        from . import paciente_whatsapp        # un paciente que abrió el enlace de citas de su doctor
        del_paciente = await paciente_whatsapp.entra(libreta(), avisos(), estado.setdefault("_pacientes", {}), cel,
                                                     m.texto[:MAX_TEXTO], datetime.now(LIMA))
        if del_paciente is not None:
            return {"respuesta": del_paciente}
        if await libreta().ficha("cli-" + cel):
            return {"respuesta": "Este celular ya tiene Secretaria VIP. Escríbale a su secretaria desde aquí mismo."}
        espera = estado.setdefault("_nuevos", {})
        cod = referidos.leer_codigo(m.texto)
        if cod:
            espera[cel] = cod
        datos = re.sub(r"(?i)^.*?\)\.?", "", m.texto) if cod else m.texto
        pendientes = estado.setdefault("_altas_propias", {})      # celular → (hora, alta) esperando su «sí, acepto»
        hora, a = pendientes.pop(cel, (None, None))
        if not (a and datetime.now(LIMA) - hora <= ESPERA_ALTA and legal.dijo_que_si(m.texto)):
            a = vw.leer_alta(f"alta {datos} {cel}")
            if not isinstance(a, str):
                pendientes[cel] = (datetime.now(LIMA), a)
                return {"respuesta": legal.pregunta_al_cliente(a.nombre)}
        if isinstance(a, str):
            return {"respuesta": "¡Hola! Soy Secretaria VIP 😊. Para registrarlo, escríbame su "
                                 "nombre y apellido, su profesión (o «ninguna») y su DNI. Ejemplo: «Ana Ríos, "
                                 "arquitecta, 41234567»."}
        quien = None
        if espera.get(cel):
            quien = next((f for f in await libreta().todas_las_fichas() if referidos.codigo(f) == espera[cel]), None)
        datos_ficha = vw.ficha_de_alta(a, "")
        datos_ficha["referido_por"] = quien.cliente_id if quien else ""
        try:
            ficha = await _registrar(datos_ficha, "whatsapp")
        except HTTPException as e:
            return {"respuesta": f"No pude registrarlo: {e.detail}"}
        espera.pop(cel, None)
        if quien:   # mañana le llega su beso o su rosa virtual (Héctor 23:39)
            from datetime import timedelta
            quien.regalo_pendiente = {"dia": (datetime.now(LIMA).date() + timedelta(days=1)).isoformat(),
                                      "amigo": ficha.nombre}
            await libreta().guardar_ficha(quien)
        return {"respuesta": f"✅ Listo, {cobro.trato_tarjeta(ficha)}. " + _elegir_plan(ficha)}

    @r.get("/bienvenida/{cliente_id}.png")
    async def tarjeta_bienvenida(cliente_id: str, x_token: str | None = Header(default=None)):
        autorizar(x_token)
        ficha = await ficha_o_404(cliente_id)
        return Response(bienvenida.tarjeta_png(ficha, config.secretaria_numero or ""), media_type="image/png")

    @r.get("/recomiendame.png")
    async def imagen_recomiendame():
        """Pública: la misma imagen neutra para todos (sin datos de nadie). WhatsApp la usa en la vista previa."""
        from .tarjeta_yape import tarjeta_recomiendame
        return Response(tarjeta_recomiendame(), media_type="image/png",
                        headers={"Cache-Control": "public, max-age=86400"})

    @r.get("/r/{cod}")
    async def enlace_recomendacion(cod: str):
        """Pública: el enlace corto que reenvía el cliente. Hoy lleva al WhatsApp de la empresa con su código;
        con SECRETARIA_URL_DESCARGA (la app en Play Store) lleva a la descarga."""
        from fastapi.responses import HTMLResponse
        from . import referidos
        cod = referidos.leer_codigo(cod)
        if not cod:
            raise HTTPException(404)
        quien = next((f for f in await libreta().todas_las_fichas() if referidos.codigo(f) == cod), None)
        nombre = (quien.nombre or quien.negocio).split()[0] if quien else ""   # solo el nombre de pila
        ir = referidos.destino(cod, nombre, config.secretaria_whatsapp, config.secretaria_url_descarga)
        img = f"{config.secretaria_url_publica.rstrip('/')}/secretaria/recomiendame.png"
        return HTMLResponse(referidos.pagina_corta(ir, img))

    @r.get("/ordenes/{cliente_id}/tarjeta.png")
    async def tarjeta_ordenes(cliente_id: str, x_token: str | None = Header(default=None)):
        """La tarjetita «Darle órdenes a su secretaria» con el trato del cliente."""
        from .tarjeta_yape import tarjeta_ordenes as armar
        autorizar(x_token)
        ficha = await ficha_o_404(cliente_id)
        return Response(armar(cobro.trato_tarjeta(ficha)), media_type="image/png")

    @r.get("/minutos")
    async def ver_minutos(cliente_id: str, x_token: str | None = Header(default=None)):
        autorizar(x_token)
        s = await minutos.saldo(libreta(), await ficha_o_404(cliente_id))
        return {"usados_min": s.usados_s // 60, "plan_min": s.plan_s // 60, "quedan_min": s.queda_s // 60}

    # ---------- vendedores y pagos ----------
    @r.post("/vendedores")
    async def crear_vendedor(v: NuevoVendedor, x_token: str | None = Header(default=None)):
        autorizar(x_token)
        try:
            codigo = comisiones.codigo_valido(v.codigo)
        except ValueError as e:
            raise HTTPException(400, str(e))
        if await libreta().vendedor(codigo):
            raise HTTPException(409, "Ese código ya existe")
        nuevo = comisiones.Vendedor(codigo, v.nombre.strip(), v.celular, trato=v.trato)
        return {"ok": True, "codigo": codigo, "clave": await _clave_nueva(nuevo)}

    async def _clave_nueva(v) -> str:
        """Su clave para entrar a /vender: se le manda por WhatsApp y aquí solo queda la huella."""
        from . import vendedor_app
        from .pagos import nombre_vendedor
        clave = vendedor_app.poner_clave(v)
        await libreta().guardar_vendedor(v)
        if estado.get("accesos_vendedor"):
            estado["accesos_vendedor"].cerrar_todas(v.codigo)
        enlace = f"{config.secretaria_url_publica.rstrip('/')}/vender"
        await avisos().enviar("secretaria_vendedor_clave", {"codigo": v.codigo, "celular": v.celular, "texto": (
            f"🔑 {nombre_vendedor(v)}, esta es su entrada para mostrar la demo y registrar clientes: {enlace}\n"
            f"Código: {v.codigo}\nClave: {clave}\nNo la comparta.")})
        return clave

    @r.post("/vendedores/{codigo}/clave")
    async def cambiar_clave(codigo: str, x_token: str | None = Header(default=None)):
        """La olvidó o se la vieron: clave nueva; la anterior y sus sesiones abiertas dejan de servir."""
        autorizar(x_token)
        v = await libreta().vendedor(comisiones.codigo_valido(codigo))
        if not v:
            raise HTTPException(404, "No existe ese vendedor")
        return {"ok": True, "codigo": v.codigo, "clave": await _clave_nueva(v)}

    # ---------- activación, desafiliación y devoluciones (activacion.py) ----------
    @r.post("/activacion/{cliente_id}/codigo")
    async def codigo_de_activacion(cliente_id: str, x_token: str | None = Header(default=None)):
        """Código nuevo para quien ya pagó (no le llegó o lo perdió). Solo lo ve la empresa, no el vendedor."""
        autorizar(x_token)
        async with candado_pagos:
            try:
                return {"ok": True, "codigo": await activacion.enviar_codigo(libreta(), avisos(),
                                                                             await ficha_o_404(cliente_id))}
            except ValueError as e:
                raise HTTPException(409, str(e))

    @r.get("/devoluciones")
    async def devoluciones(x_token: str | None = Header(default=None)):
        """A quién hay que devolverle su mes por Yape."""
        autorizar(x_token)
        return [{"cliente_id": f.cliente_id, "nombre": f.nombre, "celular": f.movil,
                 "monto": activacion.devolucion_pendiente(f), "desde": f.desafiliacion.get("fecha", ""),
                 "motivo": f.desafiliacion.get("motivo", "")}
                for f in await libreta().todas_las_fichas() if activacion.devolucion_pendiente(f)] \
            + await libreta().devoluciones_de_bajas()

    @r.post("/devoluciones/{cliente_id}/hecha")
    async def devolucion_hecha(cliente_id: str, operacion: str = "", x_token: str | None = Header(default=None)):
        """Después de yapearle: se anota y se le avisa al cliente."""
        autorizar(x_token)
        async with candado_pagos:
            if cliente_id.startswith("baja-"):      # ya borró su cuenta
                d = await libreta().baja_devuelta(cliente_id, operacion.strip()[:40])
                if not d:
                    raise HTTPException(409, "Esa cuenta no tiene devoluciones pendientes")
                await avisos().enviar("secretaria_devolucion_hecha", {"celular": d["celular"], "texto": (
                    f"💸 Le devolvimos {minutos.soles(d['monto'])} por Yape. Gracias por probar Secretaria VIP.")})
                return {"ok": True, "monto": d["monto"]}
            try:
                monto = await activacion.marcar_devuelto(libreta(), avisos(), await ficha_o_404(cliente_id),
                                                         operacion.strip()[:40], datetime.now(LIMA))
            except ValueError as e:
                raise HTTPException(409, str(e))
        return {"ok": True, "monto": monto}

    @r.get("/vendedores/{codigo}/cuenta")
    async def cuenta_vendedor(codigo: str, mes: str | None = None, x_token: str | None = Header(default=None)):
        """Lo que ve el vendedor: sus doctores, planes y comisiones. Nunca llamadas ni recados."""
        autorizar(x_token)
        v = await libreta().vendedor(comisiones.codigo_valido(codigo))
        if not v:
            raise HTTPException(404, "No existe ese vendedor")
        movs = await libreta().movimientos_de(v.codigo)
        c = comisiones.cuenta(movs, v, mes or datetime.now(LIMA).strftime("%Y-%m"), await comisiones.cancelados(libreta(), movs))
        return {**c, "texto": comisiones.texto_cuenta(c)}

    @r.post("/pagos")
    async def pago_confirmado(pg: Pago, x_token: str | None = Header(default=None)):
        """Quien revisa el Yape de la empresa confirma el pago: activa el plan o la recarga y calcula comisiones."""
        autorizar(x_token)
        if pg.recarga and pg.recarga not in RECARGAS:
            raise HTTPException(400, f"Recarga desconocida. Hay: {list(RECARGAS)}")
        if not pg.recarga and (pg.plan not in PLANES or not comisiones.es_plan_vip(pg.plan)):
            raise HTTPException(400, f"Plan de pago desconocido: {pg.plan}")
        lib = libreta()
        if not pg.cliente_id:   # ¿quién pagó? por celular o por nombre y apellido
            hallados = cobro.identificar(await lib.todas_las_fichas(), celular=pg.yape_celular, nombre=pg.yape_nombre)
            if len(hallados) != 1:
                raise HTTPException(409 if hallados else 404, {
                    "error": "Hay varios doctores que calzan; elija uno" if hallados else "No encontré a ese doctor",
                    "candidatos": [{"cliente_id": f.cliente_id, "nombre": f.nombre, "negocio": f.negocio}
                                   for f in hallados]})
            pg.cliente_id = hallados[0].cliente_id
        async with candado_pagos:
            ficha = await ficha_o_404(pg.cliente_id)
            cuesta = cobro.precio(ficha, pg.plan, pg.recarga)
            if pg.monto + 0.005 < cuesta:
                partes = "" if pg.recarga else cobro.desglose(ficha, pg.plan)
                raise HTTPException(400, f"El monto no alcanza: cuesta {minutos.soles(cuesta)}"
                                         + (f" ({partes})" if partes else ""))
            if pg.operacion and await lib.pago_existe(pg.operacion):
                raise HTTPException(409, "Ese pago de Yape ya se registró")
            try:
                return await aplicar_pago(lib, avisos(), ficha, plan=pg.plan, recarga=pg.recarga, monto=pg.monto,
                                          operacion=pg.operacion, ahora=datetime.now(LIMA))
            except PagoRepetido:
                raise HTTPException(409, "Ese pago de Yape ya se registró")
            except ValueError as e:
                raise HTTPException(409, str(e))

    @r.get("/cobro/{cliente_id}/tarjeta.png")
    async def tarjeta_cobro(cliente_id: str, x_token: str | None = Header(default=None)):
        """La imagen del Yape con el nombre y el monto de este doctor (n8n la manda por WhatsApp)."""
        autorizar(x_token)
        ficha = await ficha_o_404(cliente_id)
        pedido = await libreta().cobro_reciente(cliente_id)   # lo último que se le pidió (plan o recarga)
        if not pedido and PLANES[ficha.plan].get("prueba"):
            raise HTTPException(400, "Está en prueba gratis y aún no eligió plan: no hay nada que cobrar")
        try:
            png = cobro.tarjeta_png(ficha, pedido)
        except FileNotFoundError as e:
            raise HTTPException(503, str(e))
        return Response(png, media_type="image/png")

    @r.get("/pago/{cliente_id}/confirmacion.png")
    async def tarjeta_confirmacion(cliente_id: str, x_token: str | None = Header(default=None)):
        """La imagen de 'pago confirmado' del último pago de este doctor."""
        autorizar(x_token)
        ficha = await ficha_o_404(cliente_id)
        up = ficha.ultimo_pago or {}
        if not up.get("monto"):
            raise HTTPException(404, "Este doctor aún no tiene pagos")
        rec = up.get("recarga") or ""
        quedan = (await minutos.saldo(libreta(), ficha)).queda_s if rec else 0
        png = cobro.confirmacion_png(ficha, float(up["monto"]), RECARGAS[rec]["minutos"] if rec in RECARGAS else 0,
                                     quedan)
        return Response(png, media_type="image/png")

    # ---------- Yape conciliado solo (yape.py) ----------
    @r.post("/yape/aviso")
    async def aviso_yape(a: AvisoYape, k: str = "", x_token: str | None = Header(default=None),
                         x_api_key: str | None = Header(default=None), authorization: str | None = Header(default=None),
                         x_notification_event_id: str | None = Header(default=None),
                         x_notification_package: str | None = Header(default=None)):
        """El celular de cobro de la empresa reenvía aquí cada aviso de Yape/Plin (Notification Forwarder,
        como en Dark Kitchen). Se guarda una sola vez y se cruza con las capturas de los doctores."""
        bearer = (authorization or "").removeprefix("Bearer ").strip() if authorization else ""
        dado = x_token or x_api_key or bearer or k or ""
        # El celular de cobro usa su PROPIA clave (YAPE_TOKEN), que solo sirve aquí: si lo pierden, no
        # pueden activar planes ni tocar fichas. API_TOKEN se sigue aceptando mientras se cambia.
        if not (config.yape_token and dado and hmac.compare_digest(dado, config.yape_token)):
            autorizar(dado or None)
        titulo, cuerpo, paquete = a.todo()
        paquete = paquete or x_notification_package or ""
        ms = a.timestamp_ms or a.postTime
        cuando = datetime.fromtimestamp(ms / 1000, LIMA) if ms else datetime.now(LIMA)
        texto = f"{titulo}. {cuerpo}" if titulo and titulo not in cuerpo else cuerpo
        id_evento = ("av-" + re.sub(r"[^\w-]", "", x_notification_event_id)[:40]) if x_notification_event_id \
            else yape.id_de_aviso(paquete, titulo, cuerpo, cuando)
        y = yape.leer_aviso(texto, cuando, id_evento)
        if not y:
            return {"ok": True, "ignorado": True}   # no es plata que entra (te pide, promo...) o no hay monto
        lib = libreta()
        async with candado_pagos:
            if not await lib.guardar_yapeo(y):
                return {"ok": True, "repetido": True}
            hechos = await _conciliar()
        return {"ok": True, "monto": y.monto, "nombre": y.nombre, "conciliados": hechos}

    @r.post("/yape/captura")
    async def captura_yape(req: Request, celular: str, x_token: str | None = Header(default=None)):
        """n8n manda la captura que el doctor envió por WhatsApp (cuerpo = imagen) y el celular que la mandó."""
        autorizar(x_token)
        tipo = (req.headers.get("content-type") or "").split(";")[0].strip()
        if tipo not in ("image/jpeg", "image/png", "image/webp"):
            raise HTTPException(415, "Mande la captura como imagen")
        imagen = await req.body()
        if not imagen or len(imagen) > MAX_AUDIO:
            raise HTTPException(413, "Imagen vacía o muy grande")
        lib = libreta()
        hallados = cobro.identificar(await lib.todas_las_fichas(), celular=normalizar(celular))
        if len(hallados) != 1:
            return {"respuesta": "Recibí su captura. No encuentro su celular entre nuestros clientes; "
                                 "una persona la revisará y le escribirá."}
        return await _captura(imagen, tipo, celular)

    async def _captura(imagen: bytes, tipo: str, celular: str) -> dict:
        if not config.google_api_key:
            raise HTTPException(503, "Falta GOOGLE_API_KEY para leer la captura")
        lib = libreta()
        y = await yape.leer_captura(config.google_api_key, imagen, tipo, voz.MODELO_TEXTO, datetime.now(LIMA))
        if not y:
            return {"respuesta": NO_ES_YAPE}
        y.celular = normalizar(celular)
        # El código de Yape tiene 3 números: sin tope, alguien mandaría mil capturas inventadas hasta acertar.
        hoy = datetime.now(LIMA)
        vistas = estado.setdefault("_capturas", {})
        recientes = [t for t in vistas.get(y.celular, []) if (hoy - t).days < 1]
        if len(recientes) >= MAX_CAPTURAS_DIA:
            return {"respuesta": "Ya recibí varias capturas suyas hoy. Una persona las revisará y le escribirá."}
        vistas[y.celular] = [*recientes, hoy]
        async with candado_pagos:
            await lib.guardar_yapeo(y)
            hechos = await _conciliar()
        if hechos:
            return {"respuesta": hechos[0]["al_doctor"]}
        if not y.codigo and not y.operacion:
            return {"respuesta": "Recibí su captura, pero no se ve el código de seguridad de 3 números. ¿Me la manda "
                                 "completa? Con ese código confirmo que el pago es suyo."}
        return {"respuesta": "Recibí su captura. En cuanto nos llegue el Yape le activo su mes y le aviso por aquí."}

    estado["captura"] = _captura

    @r.post("/documento")
    async def documento(req: Request, celular: str, x_token: str | None = Header(default=None)):
        """n8n manda AQUÍ toda foto que el jefe envía por WhatsApp (cuerpo = imagen; Héctor 19-dic).

        Captura de Yape → como siempre (/yape/captura). Receta, factura o citación → si activó la función,
        ella la lee y contesta lo que entendió con «¿Está bien?» (aún no guarda nada); si no la activó, se lo
        ofrece. La foto solo vive en memoria: nunca se guarda en disco ni en los registros (Ley 29733)."""
        from . import documentos
        autorizar(x_token)
        tipo = (req.headers.get("content-type") or "").split(";")[0].strip()
        if tipo not in documentos.TIPOS_IMAGEN:
            raise HTTPException(415, "Mande el documento como foto (JPG, PNG o WEBP)")
        imagen = await req.body()
        if not imagen or len(imagen) > documentos.MAX_IMAGEN:
            raise HTTPException(413, "Foto vacía o muy grande")
        lib = libreta()
        hallados = cobro.identificar(await lib.todas_las_fichas(), celular=normalizar(celular))
        if len(hallados) != 1:
            return {"respuesta": "Recibí su foto. No encuentro su celular entre nuestros clientes; "
                                 "una persona la revisará y le escribirá."}
        ficha, ahora = hallados[0], datetime.now(LIMA)
        if activacion.por_pagar(ficha):              # aún no está activa: lo único que se le lee es su Yape
            return await _captura(imagen, tipo, celular)
        if not ficha.activa(documentos.HABILIDAD):   # apagada: puede ser su Yape; si no, le ofrecemos activarla
            r_ = await _captura(imagen, tipo, celular)
            del imagen
            if r_["respuesta"] == NO_ES_YAPE:
                documentos.guardar_pendiente(estado, ficha.cliente_id, ahora)
                return {"respuesta": documentos.OFERTA}
            return r_
        if not config.google_api_key:
            raise HTTPException(503, "Falta GOOGLE_API_KEY para leer el documento")
        doc = await documentos.leer(config.google_api_key, imagen, tipo, voz.MODELO_TEXTO, ahora.date())
        if doc and doc.tipo == "yape":
            r_ = await _captura(imagen, tipo, celular)
            del imagen
            return r_
        del imagen
        if not doc:
            return {"respuesta": "No pude leer esa foto. ¿Me la manda de nuevo, derechita, con buena luz y sin "
                                 "cortar los bordes?"}
        texto = documentos.propuesta(doc, ahora.date())
        documentos.guardar_pendiente(estado, ficha.cliente_id, ahora, doc)
        _, avisar, seg = await minutos.cobrar_lectura(lib, ficha, texto, ahora, "lectura de una foto",
                                                      segundos=documentos.SEGUNDOS_POR_FOTO)
        if avisar:
            s_ = await minutos.saldo(lib, ficha)
            await avisos().enviar("secretaria_minutos", {
                "cliente_id": ficha.cliente_id, "minutos_quedan": s_.queda_s // 60,
                "texto": await minutos.mensaje_minutos_bajos(lib, ficha, s_, aviso_voz.vocativo(ficha))})
        return {"respuesta": texto, "segundos": seg}

    async def _documento_pendiente(ficha: Ficha, texto: str, ahora: datetime) -> dict | None:
        from . import documentos
        return await documentos.responder(libreta(), avisos(), ficha, texto, ahora, estado,
                                          config.google_api_key or "", voz.MODELO_TEXTO)

    async def _conciliar() -> list[dict]:
        """Cruza cada captura pendiente con un aviso de Yape. Lo que calza se activa solo; lo demás espera."""
        lib, hechos = libreta(), []
        avisos_yape = await lib.yapeos_pendientes("aviso")
        for cap in await lib.yapeos_pendientes("captura"):
            hallados = cobro.identificar(await lib.todas_las_fichas(), celular=cap.celular)
            if len(hallados) != 1:
                continue
            ficha = hallados[0]
            # El cobro que le mandamos (código interno + monto, ligado a su celular) dice qué compró.
            pedido = await lib.cobro_pendiente(ficha.cliente_id, cap.monto)
            # Cliente nuevo: la captura la puede subir su vendedor, así que no basta el monto; tiene que calzar
            # el código de seguridad, la operación o el nombre (nadie se queda con el Yape de otro).
            nuevo = activacion.por_pagar(ficha)
            aviso = next((a for a in avisos_yape if yape.calza(cap, a, por_monto=bool(pedido) and not nuevo)), None)
            compra = cobro.concepto(pedido) if pedido else yape.que_pago(ficha, cap.monto)
            if not aviso:
                continue
            operacion = cap.operacion or aviso.operacion or aviso.id
            # Con cobro pendiente basta celular + monto + aviso; sin él, también debe calzar el nombre.
            if not compra or (nuevo and compra[0] == "recarga") or (not pedido and not yape.nombre_calza(ficha, aviso)) or await lib.pago_existe(operacion):
                # paga otra persona o el monto no es de un plan: lo confirma una persona
                await avisos().enviar("secretaria_yape_por_revisar", {
                    "cliente_id": ficha.cliente_id, "monto": cap.monto, "nombre_yape": aviso.nombre,
                    "doctor": ficha.nombre})
                cap.usado = aviso.usado = True
                await lib.marcar_yapeo_usado(cap)
                await lib.marcar_yapeo_usado(aviso)
                continue
            cap.usado = aviso.usado = True
            await lib.marcar_yapeo_usado(cap)
            await lib.marcar_yapeo_usado(aviso)
            if pedido:
                await lib.marcar_cobro_pagado(pedido)
            tipo, cual = compra
            try:
                hechos.append(await aplicar_pago(lib, avisos(), ficha, plan=cual if tipo == "plan" else "",
                                                 recarga=cual if tipo == "recarga" else "", monto=cap.monto,
                                                 operacion=operacion, ahora=datetime.now(LIMA)))
            except PagoRepetido:
                continue
        return hechos

    estado["conciliar"] = _conciliar   # el simulador lo usa tras una captura escrita a mano

    @r.get("/vendedores/{codigo}/por-pagar")
    async def por_pagar(codigo: str, x_token: str | None = Header(default=None)):
        """Lo que ya toca pagarle por Yape al vendedor (ventas con 8 días, renovaciones con 15; sin cancelados)."""
        autorizar(x_token)
        todos = await libreta().movimientos_de(comisiones.codigo_valido(codigo))
        movs = comisiones.por_pagar(todos, datetime.now(LIMA).date(), await comisiones.cancelados(libreta(), todos))
        return {"total": round(sum(m.monto for m in movs), 2), "ids": [m.id for m in movs]}

    @r.post("/vendedores/{codigo}/liquidar")
    async def liquidar(codigo: str, x_token: str | None = Header(default=None)):
        """Después de pagarle por Yape: marca como pagado todo lo que ya le tocaba."""
        autorizar(x_token)
        codigo = comisiones.codigo_valido(codigo)
        n, total = await libreta().marcar_comisiones_pagadas(codigo, datetime.now(LIMA).date())
        v = await libreta().vendedor(codigo)
        if n and v:
            from .pagos import nombre_vendedor
            await avisos().enviar("secretaria_comision_pagada", {
                "codigo": codigo, "celular": v.celular,
                "texto": f"💸 {nombre_vendedor(v)}, le acabamos de yapear {minutos.soles(total)} por {n} comisión(es) "
                         f"de la Secretaria VIP. ¡Gracias por su trabajo!"})
        return {"ok": True, "movimientos": n, "total": total}

    @r.post("/recargas")
    async def acreditar_recarga(rc: Recarga, x_token: str | None = Header(default=None)):
        """Lo llama el panel (o n8n) cuando el pago de la recarga se confirmó."""
        autorizar(x_token)
        ficha = await ficha_o_404(rc.cliente_id)
        if rc.paquete not in RECARGAS:
            raise HTTPException(400, f"Paquete desconocido. Hay: {list(RECARGAS)}")
        if not rc.operacion.strip():
            raise HTTPException(400, "Falta el número de operación del Yape (cada pago suma una sola vez)")
        lib = libreta()
        async with candado_pagos:   # el mismo pago, mandado dos veces o en paralelo, suma una sola vez
            if await lib.pago_existe(rc.operacion) or not await lib.registrar_pago(
                    ficha.cliente_id, "recarga_" + rc.paquete, RECARGAS[rc.paquete]["precio"],
                    datetime.now(LIMA), [], rc.operacion):
                raise HTTPException(409, "Ese pago ya se registró")
            s = await minutos.recargar(lib, ficha, rc.paquete)
        r = RECARGAS[rc.paquete]
        await avisos().enviar("secretaria_recarga_hecha", {
            "cliente_id": ficha.cliente_id,
            "texto": f"✅ Se sumaron {r['minutos']} min. Ahora le quedan {minutos.decir_tiempo(s.queda_s)} este mes."})
        return {"ok": True, "quedan_min": s.queda_s // 60, "plan_min": s.plan_s // 60}

    async def _alta_o_baja(ficha: Ficha, texto: str, ahora: datetime) -> dict | None:
        """«desafiliarme» y el código de activación. A quien no está activo solo se le atiende eso y su pago."""
        lib, t = libreta(), texto.strip().lower().strip(" .!¡«»\"")
        if re.fullmatch(r"(quiero |deseo )?(desafiliarme|desafiliar|desaf[ií]liame|darme de baja|dame de baja|"
                        r"cancelar (mi )?(suscripci[oó]n|servicio|plan))", t):
            if activacion.por_pagar(ficha) and not activacion.por_devolver(ficha, ahora):
                return {"respuesta": "Su Secretaria VIP ya está apagada. " + activacion.QUITAR_DESVIO}
            return {"respuesta": f"{activacion.pregunta(ficha, ahora)}\nSi está de acuerdo, escríbame "
                                 "«sí, desafiliarme»."}
        if re.fullmatch(r"(s[ií],? |confirmo,? )(quiero )?desafiliarme", t):
            async with candado_pagos:
                r_ = await activacion.desafiliar(lib, avisos(), ficha, ahora, por_chat=True)
            return {"respuesta": "👋 " + r_["texto"]}
        if not activacion.por_pagar(ficha):
            return None
        if ficha.por_activar:
            if activacion.leer_codigo(texto):
                async with candado_pagos:
                    if await activacion.activar(lib, avisos(), ficha, texto, ahora):
                        legal.aceptar(ficha, "whatsapp", ahora)     # el mensaje del código le dice que activar es aceptar
                        await lib.guardar_ficha(ficha)
                        return {"respuesta": "✅ ¡Activada! Ya le mandé los primeros pasos."}
                return {"respuesta": "Ese código no es el último que le mandé. Revíselo, o pida uno nuevo a su vendedor."}
            return {"respuesta": "Ya recibimos su pago. Escríbame su código de activación (8 letras y números) o "
                                 "póngalo en la app, y empezamos."}
        o = interpretar(texto)
        if o.tipo == "elegir_plan":
            return await _pedir(ficha, o.datos["plan"])
        return {"respuesta": _elegir_plan(ficha)}

    @r.post("/whatsapp")
    async def whatsapp(m: Mensaje, x_token: str | None = Header(default=None)):
        """Devuelve el texto que n8n contesta al profesional por WhatsApp."""
        autorizar(x_token)
        lib = libreta()
        ficha = await ficha_o_404(m.cliente_id)
        ahora = datetime.now(LIMA)
        dicho = await _alta_o_baja(ficha, m.texto[:MAX_TEXTO], ahora)
        if dicho:
            return dicho
        ficha.ultimo_mensaje = ahora.isoformat()     # nos escribió: 24 h en las que WhatsApp no cobra
        # Respondió al timbrazo: cualquier saludo ("hola", "buenos días") abre la conversación.
        hoy_timbre = ficha.timbrazo[:10] == ahora.date().isoformat()
        respondio_timbrazo = hoy_timbre and bool(re.match(
            r"(hola|al[oó]|buen[oa]s?|buen d[ií]a|s[ií]|ok|aqu[ií]|dime|d[ií]game|qu[eé] pas)", m.texto.strip().lower()))
        ficha.timbrazo = ""      # ya escribió: no hace falta el segundo timbrazo
        await lib.guardar_ficha(ficha)
        if respondio_timbrazo:   # le dimos el timbrazo y escribió: ahora le pedimos su agenda, ya gratis
            from .resumen import enviar_tarjeta_ordenes   # agenda_de_hoy ya viene de arriba (importarla aquí rompía «agenda»)
            await enviar_tarjeta_ordenes(lib, avisos(), ficha, ahora)
            pedido = (f"{aviso_voz.vocativo(ficha)}, buenos días. Por favor, dígame su agenda de hoy: sus "
                      "compromisos y las llamadas que espera. Mantenga presionado el micrófono y hábleme.")
            agenda_txt = await agenda_de_hoy(lib, ficha, ahora.date()) if ficha.activa("agenda_manana") else ""
            return {"respuesta": (agenda_txt + "\n\n" if agenda_txt else "") + "🔊 " + pedido, "voz": pedido}
        from . import cuenta
        if cuenta.pide_cerrar(m.texto):   # celular perdido o entrada que no fue suya: antes que todo lo demás
            return {"respuesta": await cuenta.cerrar_sesiones(lib, estado.get("accesos"), ficha)}
        dicho = cuenta.poner_clave(ficha, m.texto)
        if dicho:
            await lib.guardar_ficha(ficha)
            return {"respuesta": dicho}
        # ¿Contesta a «¿Está bien?» de la foto que mandó, o a «¿la activo?»? (antes que el «sí» de la tarjeta)
        r_ = await _documento_pendiente(ficha, m.texto[:MAX_TEXTO], ahora)
        if r_:
            return r_
        from . import web_negocio   # «aprende de mi web…», su «sí» para guardarlo, «olvida mi web»
        r_ = await web_negocio.responder(lib, avisos(), ficha, m.texto[:MAX_TEXTO], ahora,
                                         config.google_api_key or "", voz.MODELO_TEXTO)
        if r_:
            return r_
        from . import documentos
        dicho = documentos.activar_por_texto(ficha, m.texto[:MAX_TEXTO])
        if dicho:
            await lib.guardar_ficha(ficha)
            return {"respuesta": dicho}
        from . import respuestas
        r_ = await respuestas.responder(lib, avisos(), ficha, m.texto, ahora, libre=False)
        if r_:   # la dirección de la cita que le pidió la secretaria: con eso le escribe a quien llamó
            return r_
        if re.fullmatch(r"(conectar|conecta|conectame|vincular|enlazar) (mi |el |con )?(google|google calendar|calendario de google)[.!?]*",
                        m.texto.strip().lower()):
            from . import google_calendar
            if google_calendar.disponible():
                return {"respuesta": google_calendar.textos(ficha, google_calendar.enlace_conectar(
                    ficha.cliente_id, config.api_token))}
            m.texto = "calendario"   # sin Google configurado en el servidor: el calendario .ics de siempre
        if re.fullmatch(r"(desconectar|desconecta|quitar|desvincular) (mi |el )?(google|google calendar|calendario de google)[.!?]*",
                        m.texto.strip().lower()):
            from . import google_calendar
            await google_calendar.revocar(ficha)
            await lib.guardar_ficha(ficha)
            return {"respuesta": "✅ Desconecté su Google Calendar. Ya no veo sus horas ni pongo citas ahí. "
                                 "Su calendario de solo lectura sigue funcionando (escríbame «calendario»)."}
        if re.fullmatch(r"(mi )?(calendario|agenda en (mi )?calendario|google calendar)[.!?]*", m.texto.strip().lower()):
            from . import calendario
            url = calendario.enlace(config.secretaria_url_publica or "", ficha.cliente_id, config.api_token,
                                    ficha.calendario_version)
            return {"respuesta": "📅 Todo lo que le anoto (citas, compromisos, llamadas, pagos y cumpleaños) está en "
                                 f"su calendario: {url}\nEn Google Calendar: «Otros calendarios» → «Desde URL» y pegue el "
                                 "enlace. En iPhone: toque el enlace y «Suscribirse». Se actualiza solo." + (
                                     "\n\n¿Quiere que además vea sus horas ocupadas y le ponga cada cita al instante? "
                                     "Escríbame «conectar google»." if _google_ofrecer(ficha) else "")}
        if re.fullmatch(r"(recomendar|recomendarte|recomendarla|recomi[eé]ndame|compartir|compartirte|referir|"
                        r"quiero recomendarte|invitar a un amigo)[.!?]*", m.texto.strip().lower()):
            from . import referidos
            url = config.secretaria_url_publica
            # dos mensajes: el aviso para él/ella y, aparte, el que reenvía (imagen neutra + enlace corto)
            return {"respuesta": referidos.respuesta_compartir(ficha, aviso_voz.vocativo(ficha, inicio=False),
                                                               config.secretaria_whatsapp, url),
                    "reenviar": {"texto": referidos.mensaje_para_compartir(ficha, config.secretaria_whatsapp, url),
                                 "imagen": "/secretaria/recomiendame.png"}}
        if re.fullmatch(r"(mi |el )?enlace (de |para )(mis |las )?(citas|reuniones|pacientes|clientes)[.!?]*", m.texto.strip().lower()):
            from . import paciente_whatsapp
            url = paciente_whatsapp.enlace(ficha, config.secretaria_whatsapp)
            return {"respuesta": "📅 Compártalo con sus pacientes o clientes: al tocarlo me escriben y les doy hora.\n" + url
                    if url else "Todavía no tengo el número de WhatsApp para armar su enlace."}
        from . import transferencia   # «pásame las llamadas», «no me pases llamadas», «solo pásame a mi familia»
        dicho = transferencia.responder(ficha, m.texto[:MAX_TEXTO])
        if dicho:
            await lib.guardar_ficha(ficha)
            return {"respuesta": dicho}
        if ficha.cambio_pendiente:   # contesta a «cambia la regla de…» (aunque sea un «sí» o un «no»)
            from . import cambios
            dicho = cambios.responder(ficha, m.texto[:MAX_TEXTO], ahora.date())
            await lib.guardar_ficha(ficha)
            if dicho:
                return {"respuesta": dicho}
        if m.texto.strip() == "👍 Todo bien":
            return {"respuesta": "Perfecto. Aquí estoy para lo que necesite."}
        if m.texto.strip() == "⏱️ Mis minutos":
            m.texto = "minutos"
        if re.fullmatch(r"(s[ií]|si+|sí por favor|si por favor|ok|claro|dale|🎙️ dar órdenes)[.!]*", m.texto.strip().lower()):
            from .resumen import enviar_tarjeta_ordenes
            await enviar_tarjeta_ordenes(lib, avisos(), ficha, ahora)
            return {"respuesta": "", "ya_enviado": True}
        if re.fullmatch(r"(no+|no gracias|ahora no|nada)[.!]*", m.texto.strip().lower()):
            ficha.ordenes_no = ahora.date().isoformat()
            await lib.guardar_ficha(ficha)
            return {"respuesta": "Entendido. Si me necesita, aquí estoy."}
        from . import consultas   # «resumen de las llamadas de la mañana», «¿llamó el señor Ernesto García?»
        dicho = await consultas.responder(lib, ficha, m.texto[:MAX_TEXTO], ahora)
        if dicho:
            return {"respuesta": dicho}
        from . import cambios   # «cambia la regla de los bancos», «borra el recordatorio del gimnasio», vacaciones
        dicho = cambios.responder(ficha, m.texto[:MAX_TEXTO], ahora.date())
        if dicho:
            await lib.guardar_ficha(ficha)
            return {"respuesta": dicho}
        o = interpretar(m.texto[:MAX_TEXTO + 100])
        if o.tipo == "recado":
            rec = await lib.crear_recado(Recado(id="", cliente_id=ficha.cliente_id, **o.datos))
            extra = " Le pediré la clave." if rec.clave else ""
            if not nombre_completo(rec.para_nombre):
                extra += " ⚠️ Dígame también su apellido: identifico a quien llama por nombre y apellido."
            return {"respuesta": f"✅ Anotado. Cuando llame {rec.para_nombre} le diré: «{rec.texto}».{extra}"}
        if o.tipo == "aviso":
            ficha.aviso_del_dia = o.datos["texto"]
            ficha.aviso_desde, ficha.aviso_hasta = datetime.now(LIMA).isoformat(), ""
            await lib.guardar_ficha(ficha)
            return {"respuesta": f"✅ Aviso para todos hoy: «{ficha.aviso_del_dia}»"}
        if o.tipo == "aviso_borrar":
            ficha.aviso_del_dia = ficha.aviso_desde = ficha.aviso_hasta = ""
            await lib.guardar_ficha(ficha)
            return {"respuesta": "✅ Aviso borrado"}
        if o.tipo == "listar":
            pend = await lib.recados(ficha.cliente_id)
            if not pend:
                return {"respuesta": "No tiene recados pendientes."}
            return {"respuesta": "Recados pendientes:\n" + "\n".join(f"• {x.para_nombre}: {x.texto}" for x in pend)}
        if o.tipo == "borrar":
            borrados = [x for x in await lib.recados(ficha.cliente_id) if mismo_nombre(x.para_nombre, o.datos["para_nombre"])]
            for x in borrados:
                await lib.borrar_recado(ficha.cliente_id, x.id)
            return {"respuesta": f"🗑️ Borré {len(borrados)} recado(s)."}
        if o.tipo == "minutos":
            hoy = await lib.llamadas_del_dia(ficha.cliente_id, datetime.now(LIMA).date())
            texto = await cuenta_de_minutos(lib, ficha, hoy)
            desglose = await minutos.desglose_del_mes(lib, ficha)
            return {"respuesta": texto + ("\nEn este período los usó así:\n" + "\n".join(desglose) if desglose else "")}
        if o.tipo == "recargar":
            paquete = o.datos.get("paquete")
            if paquete not in RECARGAS:
                opciones = "\n".join(f"• recargar {k}: {r['minutos']} min por {minutos.soles(r['precio'])}"
                                      for k, r in RECARGAS.items())
                return {"respuesta": "¿Cuántos minutos quiere recargar?\n" + opciones}
            return await _pedir(ficha, "recarga_" + paquete)
        if o.tipo == "subir_plan":
            sig = minutos.plan_siguiente(ficha)
            if not sig:
                return {"respuesta": "Ya tiene el plan más grande. Si necesita más, escriba «recargar 60»."}
            return await _pedir(ficha, sig[0])
        if o.tipo == "elegir_plan":
            return await _pedir(ficha, o.datos["plan"])
        if o.tipo == "pagar":    # «pagar», «yape», «qr»: el QR de su plan; en prueba, que elija uno
            if ficha.plan in PLANES and not PLANES[ficha.plan].get("prueba"):
                return await _pedir(ficha, ficha.plan)
            return {"respuesta": _elegir_plan(ficha)}
        if o.tipo == "trato":
            try:
                tratamiento.aplicar(ficha, tratamiento=o.datos.get("tratamiento"),
                                    nombre=o.datos.get("nombre"), profesion=o.datos.get("profesion"))
            except ValueError as e:
                return {"respuesta": f"No entendí. {e}. Ejemplo: «llámame señorita»."}
            await lib.guardar_ficha(ficha)
            return await _saludo_para_escuchar(ficha, "✅ Listo. Desde ahora contesto así:")
        if o.tipo == "configurar":
            ficha.configurada = False   # su próxima llamada entra en modo configuración
            await lib.guardar_ficha(ficha)
            await avisos().enviar("secretaria_configurar_pedida", {"cliente_id": ficha.cliente_id})
            numero = config.secretaria_numero or "número de su secretaria"
            app = f"\nO descargue la app y toque «Configura tu secretaria»: {config.secretaria_app_url}" \
                if config.secretaria_app_url else ""
            return {"respuesta": f"🎙️ Vamos a configurar su secretaria conversando. Llámela desde este celular al "
                                 f"{numero}: ella le cuenta lo que sabe hacer y usted le dice sí o no a cada cosa. "
                                 f"Son unos 5 minutos.{app}"}
        if o.tipo == "escuchar_saludo":
            return await _saludo_para_escuchar(ficha, "Así contesto sus llamadas:")
        if o.tipo == "hecho":
            n = await lib.marcar_tareas_hechas(ficha.cliente_id, o.datos["nombre"])
            return {"respuesta": f"✅ Marqué {n} pendiente(s) como hechos." if n else "No encontré ese pendiente."}
        if o.tipo in ("resumen", "agenda"):
            armar = resumen_del_dia if o.tipo == "resumen" else agenda_de_hoy
            return {"respuesta": await armar(lib, ficha, datetime.now(LIMA).date())}
        # ¿Es la respuesta a «¿qué le respondo a la señora X?»? (solo si no es otra orden conocida)
        from .ordenes_simples import interpretar as sin_ia
        if not sin_ia(m.texto, ahora):
            r_ = await respuestas.responder(lib, avisos(), ficha, m.texto[:MAX_TEXTO], ahora)
            if r_:
                return r_
        # Texto libre: lo entiende Gemini, igual que una nota de voz.
        return await _ordenes_con_ia(ficha, texto=m.texto[:2000])

    async def _pedir(ficha: Ficha, que: str) -> dict:
        """Plan, recarga o subir de plan: se crea el cobro interno (monto ligado a su celular) y le llega
        su tarjeta de Yape con ESE monto. Cuando manda la captura, se cruza con el aviso y se activa solo."""
        c = cobro.nuevo_cobro(ficha, datetime.now(LIMA), que)
        await libreta().guardar_cobro(c)
        datos = cobro.mensaje_pedido(ficha, c, aviso_voz.vocativo(ficha))
        await avisos().enviar("secretaria_cobro", datos)
        return {"respuesta": datos["texto"], "imagen": datos["imagen"]}

    estado["pedir"] = _pedir

    async def _saludo_para_escuchar(ficha: Ficha, intro: str) -> dict:
        """Texto + nota de voz del saludo, para que el cliente lo escuche en su celular y lo corrija."""
        texto = legal.saludo(ficha)
        return {"respuesta": f"{intro}\n«{texto}»\nPara cambiarlo: «llámame señor / señora / señorita / "
                             f"por mi nombre» o «mi nombre: ...». Opciones: {', '.join(tratamiento.opciones(ficha))}.",
                "audio": await aviso_voz.sintetizar(texto, asistente.voz_piper(ficha))}

    async def _ordenes_con_ia(ficha: Ficha, texto: str = "", audio: bytes = b"", tipo_audio: str = "") -> dict:
        if texto and not audio:   # las órdenes de siempre se entienden sin IA (gratis, al instante)
            from .ordenes_simples import interpretar as sin_ia
            simples = sin_ia(texto, datetime.now(LIMA))
            if simples:
                hechas = await aplicar(libreta(), ficha, simples, avisos=avisos())
                return {"respuesta": "Listo, jefe:\n" + "\n".join(f"• {h}" for h in hechas)}
        if not config.google_api_key:
            raise HTTPException(503, "Falta GOOGLE_API_KEY para entender órdenes libres")
        ordenes = await voz.interpretar(config.google_api_key, ficha, datetime.now(LIMA),
                                        texto=texto, audio=audio, tipo_audio=tipo_audio or "audio/ogg")
        if not ordenes:
            return {"respuesta": "No entendí ninguna orden. Ejemplo: «Si me llama Carmen Suárez dile que la "
                                 "sentencia está para el jueves; yo la llamo el viernes»."}
        hechas = await aplicar(libreta(), ficha, ordenes, avisos=avisos())
        return {"respuesta": "Listo, jefe:\n" + "\n".join(f"• {h}" for h in hechas)}

    async def _nombres_conocidos(lib, ficha: Ficha) -> list[str]:
        """Sus contactos: agenda de contactos, pases directos, recados y quienes llamaron en 90 días."""
        from datetime import timedelta
        nombres = list(ficha.contactos) + [p.get("nombre", "") for p in ficha.pase_directo]
        nombres += [x.para_nombre for x in await lib.recados(ficha.cliente_id)]
        nombres += [x.nombre for x in await lib.llamadas_desde(ficha.cliente_id, datetime.now(LIMA) - timedelta(days=90))
                    if x.nombre and x.nombre != "usted"]
        vistos, salida = set(), []
        for n in nombres:
            clave = " ".join(n.lower().split())
            if n and nombre_completo(n) and clave not in vistos:
                vistos.add(clave)
                salida.append(" ".join(n.split()))
        return salida

    @r.post("/ordenes-voz")
    async def ordenes_voz(o: OrdenVoz, x_token: str | None = Header(default=None)):
        """El jefe le habla a su secretaria (botón o tarjeta «Darle órdenes»). Ella entiende, pregunta el
        apellido si falta o si hay varios con ese nombre, y le LEE todo lo que anotó (Héctor 15-dic: para
        que no diga después que no funciona). Esa lectura descuenta minutos."""
        autorizar(x_token)
        return await orden_del_jefe(await _activa_o_403(o.cliente_id), o.texto)

    async def orden_del_jefe(ficha: Ficha, texto_dicho: str) -> dict:
        """Lo mismo para el WhatsApp, el simulador y la app (activación «Secretaria + nombre»)."""
        from .ordenes import Orden
        from .ordenes_simples import interpretar as sin_ia
        lib = libreta()
        ahora = datetime.now(LIMA)
        o = OrdenVoz(cliente_id=ficha.cliente_id, texto=texto_dicho)
        trato = aviso_voz.vocativo(ficha)
        texto = " ".join((o.texto or "").split())[:MAX_TEXTO]
        esperando = estado.setdefault("_falta_apellido", {})
        pend = esperando.pop(ficha.cliente_id, None)
        if pend:
            ordenes, corto = pend
            dicho = re.sub(r"(?i)^(es|se llama|su apellido es|el apellido es|apellido)\s+", "", texto).strip(" .")
            completo = dicho if mismo_nombre(dicho, corto) and nombre_completo(dicho) else f"{corto} {dicho}".strip()
            completo = " ".join(w[:1].upper() + w[1:] for w in completo.split())
            for x in ordenes:
                if x.nombre == corto:
                    x.nombre = completo
        else:
            from . import cambios, consultas, respuestas
            r_ = await _documento_pendiente(ficha, texto, ahora)   # «sí» / corrección a la foto, dicho por voz
            if r_:
                return {**r_, "voz": re.sub(r"[✅🧾📄💊💳•⚠️]\s*", "", r_["respuesta"]).replace("\n", " ")}
            dicho = await consultas.responder(lib, ficha, texto, ahora)
            if dicho:     # pregunta por sus llamadas: se la lee (y se cobra la lectura)
                voz_ = re.sub(r"[📋•✅❌📝❗]\s*", "", dicho).replace("\n", " ")
                await minutos.cobrar_lectura(lib, ficha, voz_, ahora, "lectura de sus llamadas")
                return {"respuesta": dicho, "voz": voz_}
            dicho = cambios.responder(ficha, texto, ahora.date())
            if dicho:     # cambio al instante, dicho por voz
                await lib.guardar_ficha(ficha)
                voz_ = re.sub(r"[✅❌🗑️🌴]\s*", "", dicho.split("\n")[0])
                await minutos.cobrar_lectura(lib, ficha, voz_, ahora, "lectura de sus órdenes")
                return {"respuesta": dicho, "voz": voz_}
            ordenes = sin_ia(texto, ahora)
            r_ = await respuestas.responder(lib, avisos(), ficha, texto, ahora, libre=not ordenes)
            if r_:   # respondió a «¿qué le respondo a la señora X?» o eligió cómo avisarle
                return r_
            if not ordenes and config.google_api_key:
                ordenes = await voz.interpretar(config.google_api_key, ficha, ahora, texto=texto)
            if not ordenes:
                pregunta = (f"{trato}, no le entendí bien. Por ejemplo: «dile a la señora Juana Pérez que venga mañana "
                            "a las 4», «me va a llamar mi hermana Pepita García» o «recuérdame llamar a Pedro Ruiz a las 3».")
                return {"respuesta": pregunta, "voz": pregunta}
        conocidos = await _nombres_conocidos(lib, ficha)
        for x in ordenes:
            if not isinstance(x, Orden) or not x.nombre or nombre_completo(x.nombre):
                continue
            iguales = [n for n in conocidos if mismo_nombre(n, x.nombre)]
            if len(iguales) == 1:
                x.nombre = iguales[0]
                continue
            esperando[ficha.cliente_id] = (ordenes, x.nombre)
            pregunta = f"{trato}, ¿cuál es el apellido de {x.nombre}?"
            if len(iguales) > 1:
                pregunta += (f" En sus contactos tiene {len(iguales)} personas llamadas {x.nombre}: "
                             + ", ".join(iguales[:5]) + ".")
            await minutos.cobrar_lectura(lib, ficha, pregunta, ahora, "pregunta de su secretaria")
            return {"respuesta": pregunta, "voz": pregunta}
        hechas = await aplicar(lib, ficha, ordenes, ahora, avisos=avisos())
        lectura = (f"{trato}, esto es lo que entendí y dejé anotado:\n" + "\n".join(f"• {h}" for h in hechas)
                   + "\nSi algo está mal, dígamelo y lo corrijo.")
        _, avisar, seg = await minutos.cobrar_lectura(lib, ficha, lectura, ahora)
        estado.setdefault("_ultima_orden", {})[ficha.cliente_id] = ahora
        if avisar:
            s = await minutos.saldo(lib, ficha)
            await avisos().enviar("secretaria_minutos", {
                "cliente_id": ficha.cliente_id, "minutos_quedan": s.queda_s // 60,
                "texto": await minutos.mensaje_minutos_bajos(lib, ficha, s, aviso_voz.vocativo(ficha))})
        return {"respuesta": lectura, "voz": lectura, "segundos": seg}

    estado["orden_del_jefe"] = orden_del_jefe   # la usa la app (api_app.py: /app/orden)

    @r.post("/meta")
    async def meta_entrante(cuerpo: dict, x_token: str | None = Header(default=None)):
        """n8n reenvía aquí, tal cual, lo que Meta le manda cuando alguien escribe al WhatsApp de la Secretaria:
        {"crudo_b64": cuerpo crudo en base64, "firma": cabecera X-Hub-Signature-256}. Sin firma válida no se
        atiende (nadie puede hacerse pasar por el jefe). Se contesta al toque y se procesa aparte."""
        import os
        from . import whatsapp_meta
        autorizar(x_token)
        puente = estado.get("whatsapp")
        if puente is None:
            raise HTTPException(503, "WhatsApp de la Secretaria apagado")
        try:
            datos = whatsapp_meta.leer_reenvio(cuerpo, os.getenv("META_APP_SECRET", ""))
        except PermissionError:
            raise HTTPException(401, "Firma de Meta inválida")
        except ValueError:
            raise HTTPException(400, "Cuerpo ilegible")
        tareas = estado.setdefault("tareas_meta", set())
        t = asyncio.create_task(puente.recibir(datos))
        tareas.add(t)
        t.add_done_callback(tareas.discard)
        return {"ok": True}

    @r.post("/nota-voz")
    async def nota_voz(req: Request, cliente_id: str, x_token: str | None = Header(default=None)):
        """n8n descarga la nota de voz de WhatsApp y la manda aquí tal cual (cuerpo = audio)."""
        autorizar(x_token)
        ficha = await _activa_o_403(cliente_id)
        tipo = (req.headers.get("content-type") or "").split(";")[0].strip()
        if tipo not in TIPOS_AUDIO:
            raise HTTPException(415, f"Audio no soportado: {tipo}")
        audio = await req.body()
        if not audio or len(audio) > MAX_AUDIO:
            raise HTTPException(413, "Nota de voz vacía o muy larga (máx. ~3 min)")
        return await _ordenes_con_ia(ficha, audio=audio, tipo_audio=tipo)

    @r.get("/resumen")
    async def resumen(cliente_id: str, x_token: str | None = Header(default=None)):
        autorizar(x_token)
        ficha = await ficha_o_404(cliente_id)
        hoy = datetime.now(LIMA).date()
        return {"agenda": await agenda_de_hoy(libreta(), ficha, hoy),
                "resumen": await resumen_del_dia(libreta(), ficha, hoy)}

    @r.get("/calendario/{cliente_id}.ics")
    async def calendario_ics(cliente_id: str, k: str = ""):
        """Calendario de solo lectura para Google Calendar / iPhone. La clave va en el enlace (no el API_TOKEN)."""
        import hmac as _hmac
        from datetime import timedelta
        from . import calendario
        ficha = await libreta().ficha(cliente_id)
        # Sin API_TOKEN la clave del enlace se podría calcular: no se abre ningún calendario.
        buena = calendario.clave(cliente_id, config.api_token, ficha.calendario_version if ficha else 0)
        if not ficha or not config.api_token or not _hmac.compare_digest(k.encode(), buena.encode()):
            raise HTTPException(404, "No existe")
        lib = libreta()
        ahora = datetime.now(LIMA)
        citas = await lib.citas_entre(cliente_id, ahora - timedelta(days=7), ahora + timedelta(days=120))
        tareas = await lib.tareas_entre(cliente_id, ahora.date() - timedelta(days=7), ahora.date() + timedelta(days=120))
        return Response(calendario.armar(ficha, citas, tareas, ahora.date()), media_type="text/calendar; charset=utf-8")

    # ---------- web del negocio (web_negocio.py) ----------
    class LeerWeb(BaseModel):
        cliente_id: str
        url: str = ""

    @r.post("/web/leer")
    async def web_leer(c: LeerWeb, x_token: str | None = Header(default=None)):
        """Al dar de alta (vendedor o panel): lee la web y le pide al cliente por WhatsApp que la apruebe."""
        autorizar(x_token)
        from . import web_negocio
        ficha = await ficha_o_404(c.cliente_id)
        ahora = datetime.now(LIMA)
        r_ = await web_negocio.responder(libreta(), avisos(), ficha, f"aprende de mi web {c.url[:300]}".strip(), ahora,
                                         config.google_api_key or "", voz.MODELO_TEXTO)
        if ficha.web_pendiente:
            await avisos().enviar("secretaria_web_leida", {"cliente_id": ficha.cliente_id, "celular": ficha.movil,
                                                           "texto": r_["respuesta"]})
        return {"ok": bool(ficha.web_pendiente), "respuesta": r_["respuesta"] if r_ else ""}

    @r.post("/web/actualizar")
    async def web_actualizar(x_token: str | None = Header(default=None)):
        """n8n, una vez al mes: relee las webs ya aprobadas y avisa a quien cambió."""
        autorizar(x_token)
        from . import web_negocio
        return await web_negocio.actualizar_todas(libreta(), avisos(), config.google_api_key or "",
                                                  voz.MODELO_TEXTO, datetime.now(LIMA))

    # ---------- Google Calendar (google_calendar.py) ----------
    def _pagina(titulo: str, texto: str, codigo: int = 200):
        from fastapi.responses import HTMLResponse
        from html import escape
        return HTMLResponse(f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
                            f"<title>Secretaria VIP</title><body style='font-family:sans-serif;max-width:30em;"
                            f"margin:3em auto;padding:0 1em'><h2>{escape(titulo)}</h2><p>{escape(texto)}</p>",
                            status_code=codigo, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})

    @r.get("/google/conectar")
    async def google_conectar(e: str = ""):
        """El enlace que llegó por WhatsApp: si la firma es buena, lleva a la pantalla de permisos de Google."""
        from fastapi.responses import RedirectResponse
        from . import google_calendar
        if not google_calendar.disponible():
            return _pagina("No disponible", "La conexión con Google Calendar todavía no está activa.", 503)
        if not google_calendar.leer_estado(e, config.api_token):
            return _pagina("Enlace vencido", "Pídale a su secretaria uno nuevo: escríbale «conectar google».", 400)
        return RedirectResponse(google_calendar.url_google(e), status_code=302,
                                headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})

    @r.get("/google/vuelta")
    async def google_vuelta(state: str = "", code: str = "", error: str = ""):
        """Google vuelve aquí con el código. Se canjea, se guarda CIFRADO y se avisa por WhatsApp."""
        from . import google_calendar
        cliente_id = google_calendar.leer_estado(state, config.api_token)
        if not cliente_id or not google_calendar.disponible():
            return _pagina("Enlace vencido", "Pídale a su secretaria uno nuevo: escríbale «conectar google».", 400)
        if error or not code:
            return _pagina("No se conectó", "No aceptó el permiso. Puede intentarlo de nuevo cuando quiera.", 200)
        ficha = await libreta().ficha(cliente_id)
        if not ficha:
            return _pagina("Enlace vencido", "Pídale a su secretaria uno nuevo.", 400)
        token = await google_calendar.canjear_codigo(code[:512])
        if not token:
            return _pagina("No se conectó", "Google no dio los dos permisos (ver horas ocupadas y poner citas). "
                                            "Inténtelo de nuevo y deje marcadas las dos casillas.", 400)
        google_calendar.guardar_conexion(ficha, token, datetime.now(LIMA))
        await libreta().guardar_ficha(ficha)
        await avisos().enviar("secretaria_google_conectado", {
            "cliente_id": ficha.cliente_id, "celular": ficha.movil,
            "texto": "✅ Listo, ya veo sus horas ocupadas en Google Calendar y cada cita que agende aparecerá ahí al "
                     "instante. Para desconectarlo, escríbame «desconectar google»."})
        return _pagina("¡Listo!", "Su secretaria ya está conectada a su Google Calendar. Puede cerrar esta ventana.")

    # ---------- transferencia con aviso (transferencia.py): solo Asterisk, desde el propio VPS ----------
    @r.get("/transferencia/movil", response_class=PlainTextResponse)
    async def transferencia_movil(req: Request, llamada: str = ""):
        """El celular al que se pasa ESTA llamada ('' si no hay un intento vigente: Asterisk la devuelve)."""
        solo_local(req)
        from . import transferencia
        p = transferencia.buscar(llamada)
        if not p or p["estado"] != "llamando":
            return ""
        f = await libreta().ficha(p["cliente_id"])
        return re.sub(r"[^0-9+]", "", f.movil) if f else ""

    @r.get("/transferencia/anuncio", response_class=PlainTextResponse)
    async def transferencia_anuncio(req: Request, llamada: str = ""):
        """'anuncios/<id>' si hay audio con el nombre y el motivo; '' = solo el audio fijo."""
        solo_local(req)
        import os as _os
        from . import transferencia
        p = transferencia.buscar(llamada)
        return f"anuncios/{llamada}" if p and p.get("anuncio") and _os.path.exists(p["anuncio"]) else ""

    @r.get("/transferencia/resultado", response_class=PlainTextResponse)
    async def transferencia_resultado(req: Request, llamada: str = "", estado: str = ""):
        solo_local(req)
        from . import transferencia
        p = transferencia.marcar(llamada, re.sub(r"[^A-Za-z]", "", estado)[:20])
        return p["estado"] if p else ""

    @r.get("/marcar/resultado", response_class=PlainTextResponse)
    async def marcar_resultado(req: Request, id: str = "", estado: str = ""):
        """Asterisk cuenta cómo terminó una llamada que hizo la central (secretaria/marcador.py)."""
        solo_local(req)
        from . import marcador
        return await marcador.resultado(estado_lib(), id, re.sub(r"[^A-Za-z]", "", estado)[:20])

    @r.get("/buzon/saludo", response_class=PlainTextResponse)
    async def buzon_saludo(req: Request, cliente: str = ""):
        """Qué saludo toca Asterisk en el buzón: el de este cliente, con su nombre y su voz (25-dic)."""
        solo_local(req)
        from . import buzon
        f = await libreta().ficha(cliente) if cliente else None
        if not f:
            return buzon.SALUDO_FIJO
        return await buzon.saludo(f, f.no_disponible(datetime.now(LIMA)) or "fuera_de_horario")

    @r.get("/buzon/listo", response_class=PlainTextResponse)
    async def buzon_listo(req: Request, cliente: str = "", numero: str = "", archivo: str = ""):
        """Asterisk avisa al colgar en el buzón (extensión h de [secretaria-buzon]). Se transcribe aparte y se
        anota el recado, la cita o la emergencia (Héctor 25-dic)."""
        solo_local(req)
        from . import buzon
        tareas = estado.setdefault("tareas_buzon", set())
        t = asyncio.create_task(buzon.procesar(libreta(), avisos(), config.google_api_key or "", cliente,
                                               re.sub(r"[^0-9+]", "", numero)[:16], archivo))
        tareas.add(t)
        t.add_done_callback(tareas.discard)
        return "ok"

    @r.get("/movil", response_class=PlainTextResponse)
    async def movil(req: Request, cliente: str):
        """Para el dialplan: celular del profesional al que se transfiere.

        Las reglas de cuándo transferir las aplica la secretaria (llamada.py); aquí siempre se da
        el celular para que una emergencia pase aunque el profesional haya elegido "nadie".
        """
        solo_local(req)
        f = await libreta().ficha(cliente)
        return f.movil if f else ""

    return r
