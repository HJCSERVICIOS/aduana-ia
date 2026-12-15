"""Simulador de la Secretaria VIP: TODO el flujo sin línea telefónica, sin WhatsApp y sin Yape reales.

Héctor (15-dic, 8:56): "ármate todo el flujo y lo vamos a probar con simuladores".

Corre el mismo código de producción (las rutas /secretaria/*, los cobros, la conciliación del Yape, las
comisiones, la agenda y el resumen), pero:
- los WhatsApp que saldrían por n8n se muestran en "celulares" de pantalla (cliente, vendedora, empresa);
- la llamada se simula con un formulario (quién llama, cuánto dura, qué dice); la voz real se prueba
  aparte con Zoiper cuando esté la clave de Gemini;
- el aviso "te yapearon" y la captura del cliente se escriben a mano (sin Gemini, sin Yape real);
- hay un reloj que se adelanta (a las 9:00, a las 20:00, +1 día, +7 días) para ver agenda, resumen,
  fin de la prueba, cobro del mes y pago a vendedores sin esperar.

Uso:  python -m secretaria.simulador   → abrir http://localhost:8095/simulador
Todo vive en memoria: al reiniciar se borra. No toca Supabase, n8n, Asterisk ni la VPS.
"""

from __future__ import annotations

import base64
import sys
import uuid
from collections import defaultdict
from datetime import date as _date_real
from datetime import datetime as _datetime_real
from datetime import timedelta
from pathlib import Path

import httpx
from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.responses import HTMLResponse

from . import minutos
from .api import crear_router
from .emergencia import es_emergencia
from app.almacen import normalizar

from .libreta import LIMA, LibretaMemoria
from .modelos import LlamadaDia
from .ordenes import es_pase_directo_por_numero, es_pase_directo_por_nombre
from .ruteo import es_el_jefe
from .yape import Yapeo

# ---------------- reloj que se puede adelantar ----------------

_ADELANTO = [timedelta(0)]


class _Reloj(_datetime_real):
    @classmethod
    def now(cls, tz=None):
        return _datetime_real.now(tz) + _ADELANTO[0]


class _Hoy(_date_real):
    @classmethod
    def today(cls):
        return _Reloj.now(LIMA).date()


def _instalar_reloj():
    """Todos los módulos de la secretaria leen la hora de este reloj (solo dentro del simulador)."""
    for nombre, mod in list(sys.modules.items()):
        if not nombre.startswith("secretaria.") or nombre == __name__:
            continue
        if getattr(mod, "datetime", None) is _datetime_real:
            mod.datetime = _Reloj
        if getattr(mod, "date", None) is _date_real:
            mod.date = _Hoy


def ahora() -> _datetime_real:
    return _Reloj.now(LIMA)


_DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


def hora_texto() -> str:
    a = ahora()
    return f"{_DIAS[a.weekday()]} {a.strftime('%d/%m/%Y %H:%M')}"


# ---------------- los "celulares" donde caen los WhatsApp ----------------

EMPRESA = "empresa"


def _dur(s: int) -> str:
    return minutos.decir_tiempo(int(s)) if s else "0 s"


class Buzon:
    """Hace de n8n: cada aviso que la secretaria manda queda en el chat del celular que corresponde."""

    def __init__(self, libreta: LibretaMemoria):
        self.lib = libreta
        self.chats: dict[str, list[dict]] = defaultdict(list)
        self.http: httpx.AsyncClient | None = None
        self.imagenes: dict[str, bytes] = {}

    def poner(self, celular: str, de: str, texto: str = "", imagen: str = "", evento: str = ""):
        self.chats[celular or EMPRESA].append({"de": de, "texto": texto, "imagen": imagen, "evento": evento,
                                               "hora": ahora().strftime("%d/%m %H:%M")})

    async def foto(self, ruta: str) -> str:
        """Saca la imagen en el momento (como la bajaría n8n) para que el chat guarde la de ese día."""
        if not ruta or not self.http:
            return ""
        r = await self.http.get(ruta)
        if r.status_code != 200:
            return ""
        clave = uuid.uuid4().hex[:10]
        self.imagenes[clave] = r.content
        return f"/simulador/img/{clave}.png"

    async def enviar(self, evento: str, datos: dict):
        ficha = await self.lib.ficha(datos.get("cliente_id", "")) if datos.get("cliente_id") else None
        cel = datos.get("celular") or (ficha.movil if ficha else "")
        texto = datos.get("texto", "")
        if evento == "secretaria_resumen":   # lo que pasó en una llamada (n8n lo arma así)
            partes = [f"recado entregado: {x}" for x in datos.get("recados_entregados", [])]
            partes += [f"mensaje: {m.get('mensaje')}" for m in datos.get("mensajes", [])]
            partes += [f"cita: {c}" for c in datos.get("citas", [])]
            if datos.get("transferida"):
                partes.append("te pasé la llamada")
            texto = (f"📞 Llamó {datos.get('nombre') or datos.get('numero')} "
                     f"({_dur(datos.get('duracion_s', 0))}). " + ("; ".join(partes) or "No dejó mensaje.")
                     + f" Te quedan {datos.get('minutos_quedan')} min.")
            if ficha and ficha.modo_aviso != "inmediato":
                cel = EMPRESA  # en modo "resumen" esto no le llega al cliente: va al resumen de la noche
                texto = "(registro interno, el cliente lo verá en su resumen de la noche) " + texto
        elif evento in ("secretaria_mensaje", "secretaria_urgente"):
            texto = texto or f"{'🚨 URGENTE ' if evento.endswith('urgente') else ''}📩 {datos.get('nombre')}: " \
                             f"{datos.get('mensaje')}"
        elif evento == "secretaria_emergencia":
            texto = texto or (f"🚨 EMERGENCIA: {datos.get('nombre') or datos.get('numero') or 'alguien'} dijo "
                              f"«{datos.get('motivo', '')}». Le estoy pasando la llamada a su celular.")
        elif evento == "secretaria_directo":
            texto = texto or f"📲 Pase directo: {datos.get('nombre') or datos.get('numero')} te está llamando."
        elif evento == "secretaria_yape_por_revisar":
            cel = EMPRESA
            texto = (f"⚠️ Revisar a mano: captura de {datos.get('doctor')} por {minutos.soles(float(datos.get('monto') or 0))} "
                     f"y Yape de «{datos.get('nombre_yape')}» no calzan solos.")
        elif evento == "secretaria_configurar_pedida":
            cel = EMPRESA
            texto = "El cliente pidió configurar su secretaria por voz (su próxima llamada entra en ese modo)."
        if not texto:
            texto = f"[{evento}] " + ", ".join(f"{k}={v}" for k, v in datos.items() if k != "cliente_id")
        self.poner(cel, "secretaria", texto, await self.foto(datos.get("imagen", "")), evento)
        if evento == "secretaria_comision":   # copia para la empresa: sabe qué le debe a quién
            self.poner(EMPRESA, "secretaria", "(copia) " + texto, "", evento)


# ---------------- la app del simulador ----------------

PAGINA = Path(__file__).with_name("simulador.html")


def crear_app() -> FastAPI:
    _instalar_reloj()
    from app.config import config
    if not config.secretaria_numero:
        config.secretaria_numero = "01 640 9000 (número de prueba)"
    lib = LibretaMemoria()
    buzon = Buzon(lib)
    estado: dict = {"libreta": lib, "avisos": buzon}
    app = FastAPI(title="Simulador Secretaria VIP")
    _proteger(app)
    app.include_router(crear_router(estado, lambda _t: None, lambda _r: None))
    buzon.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://sim")
    enviados: set = set()
    r = APIRouter(prefix="/simulador")

    @r.get("", response_class=HTMLResponse)
    async def pagina():
        return PAGINA.read_text(encoding="utf-8")

    @r.get("/img/{clave}.png")
    async def img(clave: str):
        from fastapi.responses import Response
        if clave not in buzon.imagenes:
            raise HTTPException(404)
        return Response(buzon.imagenes[clave], media_type="image/png")

    @r.get("/estado")
    async def ver_estado():
        clientes = []
        for f in await lib.todas_las_fichas():
            s = await minutos.saldo(lib, f, ahora())
            from .cobro import fin_prueba
            clientes.append({"id": f.cliente_id, "nombre": f.nombre, "trato": f.profesional, "celular": f.movil,
                             "plan": f.plan, "pagado_hasta": f.pagado_hasta,
                             "fin_prueba": (fin_prueba(f) or "") and fin_prueba(f).isoformat(),
                             "queda": minutos.decir_tiempo(s.queda_s), "usados": minutos.decir_tiempo(s.usados_s),
                             "agotado": s.agotado, "vendedor": f.vendedor, "aviso": f.aviso_del_dia})
        vendedores = []
        for v in lib.vendedores.values():
            from .comisiones import cuenta
            c = cuenta([m for m in lib.movimientos if m.codigo == v.codigo], v, ahora().strftime("%Y-%m"))
            vendedores.append({"celular": v.celular, **c})
        return {"hora": hora_texto(), "clientes": clientes, "vendedores": vendedores,
                "chats": buzon.chats}

    @r.post("/reloj")
    async def reloj(p: dict):
        """Adelanta el reloj minuto a minuto, corriendo lo mismo que el programador de la VPS."""
        destino = ahora()
        if p.get("hasta"):
            h, m = (int(x) for x in p["hasta"].split(":"))
            destino = destino.replace(hour=h, minute=m, second=0, microsecond=0)
            if destino <= ahora():
                destino += timedelta(days=1)
        destino += timedelta(days=int(p.get("dias", 0)), minutes=int(p.get("minutos", 0)))
        if destino - ahora() > timedelta(days=40):
            raise HTTPException(400, "Máximo 40 días de una vez")
        t = ahora().replace(second=0, microsecond=0)
        from .resumen import revisar
        while t < destino:
            t += timedelta(minutes=1)
            _ADELANTO[0] = t - _datetime_real.now(LIMA)
            await revisar(lib, buzon, t, enviados)
        return {"hora": hora_texto()}

    @r.post("/whatsapp")
    async def whatsapp(p: dict):
        """El cliente escribe por WhatsApp a su secretaria."""
        f = await lib.ficha(p["cliente_id"])
        if not f:
            raise HTTPException(404, "Cliente no registrado")
        buzon.poner(f.movil, "cliente", p["texto"])
        antes = len(buzon.chats[f.movil])
        res = await buzon.http.post("/secretaria/whatsapp", json={"cliente_id": f.cliente_id, "texto": p["texto"]})
        if res.status_code != 200:
            buzon.poner(f.movil, "secretaria", f"(no disponible en el simulador: {res.json().get('detail')})")
            return {"ok": False}
        d = res.json()
        ya = any(m["texto"] == d.get("respuesta") for m in buzon.chats[f.movil][antes:])
        if not ya:
            buzon.poner(f.movil, "secretaria", d.get("respuesta", ""), await buzon.foto(d.get("imagen", "")))
        return {"ok": True}

    @r.post("/vendedor/whatsapp")
    async def whatsapp_vendedor(p: dict):
        """El vendedor escribe desde su celular: «alta ...», «mi cuenta»."""
        buzon.poner(p["celular"], "cliente", p["texto"])
        res = await buzon.http.post("/secretaria/vendedor/whatsapp", json={"celular": p["celular"], "texto": p["texto"]})
        buzon.poner(p["celular"], "secretaria", res.json().get("respuesta") or res.text)
        return {"ok": True}

    @r.post("/yape/aviso")
    async def aviso(p: dict):
        """Le llega a la EMPRESA el aviso de Yape ("Juan Guevara te envió un pago por S/ 75.90")."""
        texto = p.get("texto") or f"¡Yape! {p['nombre']} te envió un pago por S/ {float(p['monto']):.2f}"
        buzon.poner(EMPRESA, "yape", texto)
        res = await buzon.http.post("/secretaria/yape/aviso", json={"texto": texto})
        return res.json()

    @r.post("/yape/captura")
    async def captura(p: dict):
        """El cliente manda la captura de su Yapeo (en la VPS la lee Gemini; aquí se escribe el monto)."""
        f = await lib.ficha(p["cliente_id"])
        if not f:
            raise HTTPException(404, "Cliente no registrado")
        monto = float(p["monto"])
        buzon.poner(f.movil, "cliente", f"🧾 [captura del Yape: S/ {monto:.2f}]")
        await lib.guardar_yapeo(Yapeo(monto, p.get("nombre") or f.nombre, normalizar(f.movil),
                                      p.get("operacion") or str(uuid.uuid4().int)[:8], ahora(), "captura"))
        hechos = await estado["conciliar"]()
        if not hechos:
            buzon.poner(f.movil, "secretaria", "Recibí su captura. En cuanto nos llegue el Yape le activo y le "
                                               "aviso por aquí.")
        return {"ok": True, "conciliados": len(hechos)}

    @r.post("/llamada")
    async def llamada(p: dict):
        """Una llamada entrante al número de la secretaria (sin voz: lo que pasaría, paso a paso)."""
        f = await lib.ficha(p["cliente_id"])
        if not f:
            raise HTTPException(404, "Cliente no registrado")
        numero = normalizar(p.get("numero", ""))
        nombre = " ".join((p.get("nombre") or "").split())
        dice = p.get("mensaje", "")
        segundos = int(p.get("segundos") or 60)
        guion: list[str] = []
        s = await minutos.saldo(lib, f, ahora())
        pase = es_pase_directo_por_numero(f, numero)
        if pase:
            guion.append(f"Pase directo ({pase.get('nombre')}): suena el celular del cliente. Sin IA, sin minutos.")
            await lib.registrar_llamada(LlamadaDia(f.cliente_id, ahora(), numero, "directo", nombre=pase.get("nombre", "")))
            await buzon.enviar("secretaria_directo", {"cliente_id": f.cliente_id, "numero": numero,
                                                      "nombre": pase.get("nombre", "")})
            return {"guion": guion}
        if s.agotado and not es_el_jefe(f, numero):
            por = "terminó su prueba gratis" if f.prueba_vencida(ahora()) else \
                "venció su mes" if f.pagado_hasta and ahora().date().isoformat() > f.pagado_hasta else "no le quedan minutos"
            guion.append(f"El cliente {por}: la llamada va al BUZÓN grabado (sin IA, sin minutos).")
            await lib.registrar_llamada(LlamadaDia(f.cliente_id, ahora(), numero, "buzon", nombre=nombre))
            return {"guion": guion}
        if es_el_jefe(f, numero):
            guion.append("Es el JEFE (llama desde su celular). En la VPS pide su clave y le toma órdenes por voz "
                         "(eso necesita Gemini; aquí use el WhatsApp del cliente).")
            cobrable = 0 if not f.configurada else segundos
            if not f.configurada:
                guion.append("Primera llamada: entra en MODO CONFIGURACIÓN (gratis).")
            saldo, cruzo = await minutos.registrar(lib, f, cobrable)
            await lib.registrar_llamada(LlamadaDia(f.cliente_id, ahora(), numero, "jefe", nombre="usted",
                                                   detalle="configuración" if not f.configurada else "órdenes",
                                                   segundos=minutos.a_cobrar(cobrable)))
            if not f.configurada:
                f.configurada = True
                await lib.guardar_ficha(f)
            return {"guion": guion}
        from .tratamiento import saludo
        guion.append(f"🤖 «{saludo(f, 'Buenos días' if ahora().hour < 12 else 'Buenas tardes')} ¿Me dice su nombre, por favor?»")
        if not nombre:
            guion.append("No dio su nombre: la secretaria insiste y luego toma el mensaje igual.")
        elif len(nombre.split()) < 2:
            guion.append(f"👤 «{nombre}» → 🤖 «¿Y su apellido, por favor?» (sin apellido no entrega recados)")
        else:
            guion.append(f"👤 «{nombre}»")
        if f.aviso_del_dia:
            guion.append(f"🤖 Le da el aviso del día: «{f.aviso_del_dia}»")
        entregados = []
        if len(nombre.split()) >= 2 and f.activa("recados"):
            recs = await lib.recados_por_nombre(f.cliente_id, nombre)
            for x in recs:
                if x.clave and (p.get("clave") or "").strip().lower() != x.clave.lower():
                    guion.append("🤖 Hay un recado con clave: «¿Me confirma la palabra clave?» (no la dio: no se entrega)")
                    continue
                guion.append(f"🤖 Le entrega el recado: «{x.texto}»")
                await lib.marcar_entregado(x.id)
                entregados.append(x.texto)
        if len(nombre.split()) >= 2 and es_pase_directo_por_nombre(f, nombre):
            guion.append("Está en PASE DIRECTO por nombre: le pasa la llamada al cliente.")
        mensajes, urgente, detalle_extra = [], False, []
        if dice:
            guion.append(f"👤 «{dice}»")
            if es_emergencia(dice):
                urgente = True
                guion.append("🚨 Dijo EMERGENCIA: desvío inmediato al celular del cliente.")
                detalle_extra.append(f"EMERGENCIA: «{dice}» (le pasé la llamada)")
                await buzon.enviar("secretaria_emergencia", {"cliente_id": f.cliente_id, "nombre": nombre,
                                                             "motivo": dice, "celular": f.movil})
            else:
                urgente = bool(p.get("urgente"))
                quien = f.profesional or f.nombre
                quien = "al " + quien[3:] if quien.startswith("el ") else "a " + quien
                guion.append(f"🤖 «Muy bien, le paso su mensaje {quien}.»")
                m = {"nombre": nombre, "mensaje": dice, "urgente": urgente, "celular": numero}
                mensajes.append(m)
                if f.modo_aviso == "inmediato" or urgente:
                    from .aviso_voz import guion as guion_voz
                    await buzon.enviar("secretaria_urgente" if urgente else "secretaria_mensaje",
                                       {"cliente_id": f.cliente_id, "celular": f.movil, "celular_de_quien_llamo": numero,
                                        "texto": guion_voz(f, m, ahora()), **{k: v for k, v in m.items() if k != "celular"}})
        segundos = min(segundos, 240)   # tope de 4 minutos por llamada
        saldo, cruzo = await minutos.registrar(lib, f, segundos)
        partes = [f"recado entregado ({x})" for x in entregados] + [f"mensaje: {m['mensaje']}" for m in mensajes] \
            + detalle_extra
        await lib.registrar_llamada(LlamadaDia(f.cliente_id, ahora(), numero, "secretaria", nombre=nombre,
                                               detalle="; ".join(partes) or "colgó sin dejar mensaje",
                                               urgente=urgente, segundos=minutos.a_cobrar(segundos)))
        await buzon.enviar("secretaria_resumen", {"cliente_id": f.cliente_id, "nombre": nombre, "numero": numero,
                                                  "duracion_s": segundos, "recados_entregados": entregados,
                                                  "mensajes": mensajes, "minutos_quedan": saldo.queda_s // 60})
        guion.append(f"Duró {_dur(segundos)}; se descontaron {_dur(minutos.a_cobrar(segundos))}. "
                     f"Le quedan {minutos.decir_tiempo(saldo.queda_s)}.")
        if cruzo:
            from .aviso_voz import vocativo
            await buzon.enviar("secretaria_minutos", {
                "cliente_id": f.cliente_id, "minutos_quedan": saldo.queda_s // 60,
                "texto": await minutos.mensaje_minutos_bajos(lib, f, saldo, vocativo(f))})
        return {"guion": guion}

    conversaciones: dict = {}

    @r.post("/configurar")
    async def configurar(p: dict):
        """Llamada de configuración por voz (gratis). Sin 'texto' empieza; con 'texto' responde un paso."""
        from . import config_simulada as cs
        f = await lib.ficha(p["cliente_id"])
        if not f:
            raise HTTPException(404, "Cliente no registrado")
        texto = (p.get("texto") or "").strip()
        if not texto or f.cliente_id not in conversaciones:
            conversaciones[f.cliente_id] = c = cs.empezar(f)
            desde = 0
        else:
            c = conversaciones[f.cliente_id]
            desde = len(c.dialogo)
            cs.responder(c, f, texto)
        await lib.guardar_ficha(f)
        if c.terminada and not p.get("_avisado"):
            from .configuracion import resumen as resumen_config
            await lib.registrar_llamada(LlamadaDia(f.cliente_id, ahora(), normalizar(f.movil), "jefe", nombre="usted",
                                                   detalle="configuró su secretaria por voz", segundos=0))
            await buzon.enviar("secretaria_configurada", {"cliente_id": f.cliente_id, "texto": resumen_config(f)})
            conversaciones.pop(f.cliente_id, None)
        return {"nuevo": c.dialogo[desde:], "dialogo": c.dialogo, "terminada": c.terminada, "paso": c.paso}

    @r.post("/reiniciar")
    async def reiniciar():
        lib.__init__()
        conversaciones.clear()
        buzon.chats.clear()
        buzon.imagenes.clear()
        enviados.clear()
        _ADELANTO[0] = timedelta(0)
        return {"ok": True}

    app.include_router(r)
    return app


def _proteger(app: FastAPI):
    """Si se publica en la VPS: pide usuario y clave (SIMULADOR_CLAVE) para que nadie más lo use."""
    import hmac
    import os
    clave = os.getenv("SIMULADOR_CLAVE", "")
    if not clave:
        return
    from fastapi import Request
    from fastapi.responses import Response

    @app.middleware("http")
    async def pedir_clave(req: Request, siguiente):
        dato = req.headers.get("authorization", "")
        ok = False
        if dato.lower().startswith("basic "):
            try:
                _usuario, _, dada = base64.b64decode(dato[6:]).decode().partition(":")
                ok = hmac.compare_digest(dada, clave)
            except Exception:
                ok = False
        if not ok:
            return Response("Clave requerida", 401, {"WWW-Authenticate": 'Basic realm="Simulador Secretaria VIP"'})
        return await siguiente(req)


def _qr_de_ejemplo():
    """El simulador SIEMPRE usa un QR de muestra (dice SIMULADOR): nadie debe yapear de verdad aquí."""
    from . import cobro
    cobro.YAPE_QR_TEXTO = "SIMULADOR SECRETARIA VIP - NO PAGAR"
    cobro.YAPE_QR = ""
    cobro.YAPE_NUMERO = "900000000"


def main():
    import uvicorn
    _qr_de_ejemplo()
    import os
    # En la VPS escucha solo dentro (127.0.0.1) y se publica por el proxy con HTTPS y clave.
    uvicorn.run(crear_app(), host=os.getenv("SIMULADOR_HOST", "127.0.0.1"), port=int(os.getenv("SIMULADOR_PUERTO", "8095")))


if __name__ == "__main__":
    main()
