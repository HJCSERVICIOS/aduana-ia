"""Rutas HTTP de la Secretaria VIP (se suman a la API de Aduana, mismo puerto 8080).

- /secretaria/whatsapp : n8n reenvía aquí lo que el profesional escribe por WhatsApp.
- /secretaria/recados  : la app o un panel crean, listan y borran recados.
- /secretaria/fichas   : alta y cambios de la ficha del cliente (lo usa el vendedor).
- /secretaria/movil    : solo Asterisk (local), para transferir al profesional.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from app.config import config

from . import aviso_voz, minutos, tratamiento, voz
from .libreta import LIMA, mismo_nombre, nombre_completo
from .ordenes import aplicar
from .resumen import agenda_de_hoy, cuenta_de_minutos, resumen_del_dia
from .modelos import PLANES, Ficha, Recado
from .whatsapp import interpretar

MAX_TEXTO = 500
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


def crear_router(estado: dict, autorizar, solo_local) -> APIRouter:
    """estado["libreta"] la pone main.py al arrancar."""
    r = APIRouter(prefix="/secretaria")

    def libreta():
        if estado.get("libreta") is None:
            raise HTTPException(503, "Secretaria apagada")
        return estado["libreta"]

    async def ficha_o_404(cliente_id: str) -> Ficha:
        f = await libreta().ficha(cliente_id)
        if not f:
            raise HTTPException(404, "Cliente sin ficha de Secretaria")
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
        autorizar(x_token)
        """Registro: profesión (o ninguna), nombre y cómo quiere que lo llamen."""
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
        await libreta().guardar_ficha(ficha)
        return {"ok": True}

    @r.get("/minutos")
    async def ver_minutos(cliente_id: str, x_token: str | None = Header(default=None)):
        autorizar(x_token)
        s = await minutos.saldo(libreta(), await ficha_o_404(cliente_id))
        return {"usados_min": s.usados_s // 60, "plan_min": s.plan_s // 60, "quedan_min": s.queda_s // 60}

    @r.post("/whatsapp")
    async def whatsapp(m: Mensaje, x_token: str | None = Header(default=None)):
        """Devuelve el texto que n8n contesta al profesional por WhatsApp."""
        autorizar(x_token)
        lib = libreta()
        ficha = await ficha_o_404(m.cliente_id)
        o = interpretar(m.texto[:MAX_TEXTO + 100])
        if o.tipo == "recado":
            rec = await lib.crear_recado(Recado(id="", cliente_id=ficha.cliente_id, **o.datos))
            extra = " Le pediré la clave." if rec.clave else ""
            if not nombre_completo(rec.para_nombre):
                extra += " ⚠️ Dime también su apellido: identifico a quien llama por nombre y apellido."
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
                return {"respuesta": "No tienes recados pendientes."}
            return {"respuesta": "Recados pendientes:\n" + "\n".join(f"• {x.para_nombre}: {x.texto}" for x in pend)}
        if o.tipo == "borrar":
            borrados = [x for x in await lib.recados(ficha.cliente_id) if mismo_nombre(x.para_nombre, o.datos["para_nombre"])]
            for x in borrados:
                await lib.borrar_recado(ficha.cliente_id, x.id)
            return {"respuesta": f"🗑️ Borré {len(borrados)} recado(s)."}
        if o.tipo == "minutos":
            hoy = await lib.llamadas_del_dia(ficha.cliente_id, datetime.now(LIMA).date())
            return {"respuesta": await cuenta_de_minutos(lib, ficha, hoy)}
        if o.tipo == "trato":
            try:
                tratamiento.aplicar(ficha, tratamiento=o.datos.get("tratamiento"),
                                    nombre=o.datos.get("nombre"), profesion=o.datos.get("profesion"))
            except ValueError as e:
                return {"respuesta": f"No entendí. {e}. Ejemplo: «llámame señorita»."}
            await lib.guardar_ficha(ficha)
            return await _saludo_para_escuchar(ficha, "✅ Listo. Desde ahora contesto así:")
        if o.tipo == "escuchar_saludo":
            return await _saludo_para_escuchar(ficha, "Así contesto tus llamadas:")
        if o.tipo == "hecho":
            n = await lib.marcar_tareas_hechas(ficha.cliente_id, o.datos["nombre"])
            return {"respuesta": f"✅ Marqué {n} pendiente(s) como hechos." if n else "No encontré ese pendiente."}
        if o.tipo in ("resumen", "agenda"):
            armar = resumen_del_dia if o.tipo == "resumen" else agenda_de_hoy
            return {"respuesta": await armar(lib, ficha, datetime.now(LIMA).date())}
        # Texto libre: lo entiende Gemini, igual que una nota de voz.
        return await _ordenes_con_ia(ficha, texto=m.texto[:2000])

    async def _saludo_para_escuchar(ficha: Ficha, intro: str) -> dict:
        """Texto + nota de voz del saludo, para que el cliente lo escuche en su celular y lo corrija."""
        texto = tratamiento.saludo(ficha) + " ¿Me dice su nombre, por favor?"
        return {"respuesta": f"{intro}\n«{texto}»\nPara cambiarlo: «llámame señor / señora / señorita / "
                             f"por mi nombre» o «mi nombre: ...». Opciones: {', '.join(tratamiento.opciones(ficha))}.",
                "audio": await aviso_voz.sintetizar(texto)}

    async def _ordenes_con_ia(ficha: Ficha, texto: str = "", audio: bytes = b"", tipo_audio: str = "") -> dict:
        if not config.google_api_key:
            raise HTTPException(503, "Falta GOOGLE_API_KEY para entender órdenes libres")
        ordenes = await voz.interpretar(config.google_api_key, ficha, datetime.now(LIMA),
                                        texto=texto, audio=audio, tipo_audio=tipo_audio or "audio/ogg")
        if not ordenes:
            return {"respuesta": "No entendí ninguna orden. Ejemplo: «Si me llama Carmen Suárez dile que la "
                                 "sentencia está para el jueves; yo la llamo el viernes»."}
        hechas = await aplicar(libreta(), ficha, ordenes)
        return {"respuesta": "Listo, jefe:\n" + "\n".join(f"• {h}" for h in hechas)}

    @r.post("/nota-voz")
    async def nota_voz(req: Request, cliente_id: str, x_token: str | None = Header(default=None)):
        """n8n descarga la nota de voz de WhatsApp y la manda aquí tal cual (cuerpo = audio)."""
        autorizar(x_token)
        ficha = await ficha_o_404(cliente_id)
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
