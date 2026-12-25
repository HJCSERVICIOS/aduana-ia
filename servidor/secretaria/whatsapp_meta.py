"""WhatsApp real de la Secretaria VIP por la API oficial de Meta (WhatsApp Cloud API).

Salida: cada aviso `secretaria_*` pasa por `salida.armar()` (la misma regla que el simulador) y se manda
directo a Meta desde el servidor. Dentro de las 24 h desde el último mensaje del jefe va como texto, foto,
botones y nota de voz; fuera de esa ventana (o a terceros, vendedores y la empresa) va con la plantilla
aprobada, porque Meta no deja escribir libre.

Entrada: Meta solo llama a una dirección pública HTTPS, y la que hay es la de n8n. El flujo
`n8n/secretaria_whatsapp.json` reenvía el cuerpo CRUDO más la firma de Meta a `POST /secretaria/meta`.
Aquí se verifica la firma (META_APP_SECRET), se saca quién escribió del número que Meta certifica (nunca del
texto) y se pasa a la ruta que ya existe: /secretaria/whatsapp, /nota-voz, /documento, /vendedor/whatsapp
o /nuevo/whatsapp. La respuesta vuelve al mismo número.

Claves en el .env de la VPS (nunca por chat): SECRETARIA_WA_TOKEN, SECRETARIA_WA_PHONE_ID, META_APP_SECRET,
SECRETARIA_WA_PLANTILLA (aviso al jefe fuera de ventana), SECRETARIA_WA_PLANTILLA_TERCERO (a quien llamó),
SECRETARIA_WA_IDIOMA (es / es_PE), SECRETARIA_ADMIN_WHATSAPP (la empresa).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
from collections import OrderedDict
from datetime import datetime, timedelta

import httpx
from loguru import logger

from . import asistente, salida
from .libreta import LIMA

GRAPH = "https://graph.facebook.com"
MAX_TEXTO = 4096
MAX_PIE = 1024
MAX_PARAMETRO = 1000   # Meta corta las variables de plantilla largas


# Plantillas de Meta: nombres y variables EXACTOS del archivo que envía el hilo de Meta
# (/mnt/project-files/aduana-ia/plantillas-meta/plantillas_secretaria_vip.json, 25-dic).
#   secretaria_bienvenida: cabecera imagen; {{1}} trato y nombre, {{2}} activa hasta; botón «Configurar»
#   secretaria_resumen:    {{1}} trato y nombre, {{2}} día, {{3}} llamadas atendidas, {{4}} recados pendientes,
#                          {{5}} citas de mañana; botón «Ver detalle»
#   secretaria_cobro:      cabecera imagen; {{1}} trato y nombre, {{2}} plan, {{3}} vence el, {{4}} monto (79.90)
#   secretaria_aviso:      {{1}} trato y nombre, {{2}} el aviso (todo lo demás y el cobro ya vencido) — por aprobar
#   secretaria_recado:     {{1}} de parte de quién, {{2}} el mensaje (a quien llamó) — por aprobar
P_BIENVENIDA = os.getenv("SECRETARIA_WA_PLANTILLA_BIENVENIDA", "secretaria_bienvenida")
P_RESUMEN = os.getenv("SECRETARIA_WA_PLANTILLA_RESUMEN", "secretaria_resumen")
P_COBRO = os.getenv("SECRETARIA_WA_PLANTILLA_COBRO", "secretaria_cobro")
_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
          "noviembre", "diciembre")
# Botones de las plantillas → lo que equivale escribir
BOTONES_PLANTILLA = {"ver detalle": "resumen del día", "configurar": "configurar"}
_DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


def _monto(x: float) -> str:
    return f"{x:.2f}"   # la plantilla ya dice «S/ » y el ejemplo aprobado es 79.90


async def variables_plantilla(e, ficha, libreta, ahora: datetime) -> tuple[str, list[str], str]:
    """(nombre de plantilla, variables, imagen de cabecera) para un envío fuera de la ventana de 24 h."""
    from datetime import date, timedelta
    from . import cobro
    from .modelos import PLAN_POR_DEFECTO, PLANES
    if e.rol == "tercero":
        quien = (ficha.profesional or ficha.nombre) if ficha else "su profesional"
        return "", [quien, e.texto], ""
    trato = cobro.trato_tarjeta(ficha) if ficha else "estimado cliente"
    if ficha and e.evento == "secretaria_bienvenida":
        fin = cobro.fin_prueba(ficha)
        if not fin and ficha.pagado_hasta:
            try:
                fin = date.fromisoformat(ficha.pagado_hasta)
            except ValueError:
                fin = None
        return P_BIENVENIDA, [trato, fin.strftime("%d/%m/%Y") if fin else "-"], e.imagen
    if ficha and e.evento == "secretaria_resumen_diario" and libreta is not None:
        hoy = ahora.date()
        llamadas = await libreta.llamadas_del_dia(ficha.cliente_id, hoy)
        recados = await libreta.recados(ficha.cliente_id)
        manana = datetime.combine(hoy + timedelta(days=1), datetime.min.time(), ahora.tzinfo)
        citas = await libreta.citas_entre(ficha.cliente_id, manana, manana + timedelta(days=1))
        dia = f"{_DIAS[hoy.weekday()]} {hoy.day} de {_MESES[hoy.month - 1]}"
        return P_RESUMEN, [trato, dia, str(len(llamadas)), str(len(recados)), str(len(citas))], ""
    if ficha and e.evento in ("secretaria_cobro", "secretaria_fin_prueba"):
        plan = ficha.plan if not PLANES.get(ficha.plan, {}).get("prueba") else PLAN_POR_DEFECTO
        p = PLANES.get(plan, {})
        try:
            vence = date.fromisoformat(e.datos.get("vence") or ficha.pagado_hasta)
        except (TypeError, ValueError):
            vence = cobro.fin_prueba(ficha)
        if vence and vence >= ahora.date():
            return P_COBRO, [trato, "mensual", vence.strftime("%d/%m/%Y"),
                             _monto(float(e.datos.get("monto") or p.get("precio", 0)))], e.imagen
        # ya venció: sv_cobro dice «vence el», así que va como aviso general
    return "", [trato, e.texto], ""


def a_wa(numero: str) -> str:
    """Celular peruano de 9 dígitos → 51XXXXXXXXX (formato de Meta). Otros países se dejan como vienen."""
    d = "".join(c for c in (numero or "") if c.isdigit())
    if len(d) == 9 and d.startswith("9"):
        return "51" + d
    return d


def plano(texto: str) -> str:
    """Las variables de plantilla no aceptan saltos de línea, tabs ni más de 4 espacios seguidos."""
    t = re.sub(r"\s*\n+\s*", " · ", (texto or "").strip())
    t = re.sub(r"[\t ]{2,}", " ", t)
    return t[:MAX_PARAMETRO] or "-"


def firma_valida(secreto: str, crudo: bytes, firma: str) -> bool:
    if not secreto or not firma.startswith("sha256="):
        return False
    esperada = hmac.new(secreto.encode(), crudo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperada, firma.removeprefix("sha256="))


class WhatsAppMeta:
    def __init__(self, token: str = "", phone_id: str = "", app_secret: str = "", plantilla: str = "",
                 plantilla_tercero: str = "", idioma: str = "es", version: str = "v21.0",
                 http: httpx.AsyncClient | None = None):
        self.token, self.phone_id, self.app_secret = token, phone_id, app_secret
        self.plantilla, self.plantilla_tercero, self.idioma = plantilla, plantilla_tercero, idioma
        self.version = version
        self.http = http or httpx.AsyncClient(timeout=20.0)
        self.enviados: list[dict] = []   # lo último que salió (para revisar en pruebas)

    @classmethod
    def desde_env(cls) -> "WhatsAppMeta":
        return cls(os.getenv("SECRETARIA_WA_TOKEN", ""), os.getenv("SECRETARIA_WA_PHONE_ID", ""),
                   os.getenv("META_APP_SECRET", ""), os.getenv("SECRETARIA_WA_PLANTILLA", "secretaria_aviso"),
                   os.getenv("SECRETARIA_WA_PLANTILLA_TERCERO", "secretaria_recado"),
                   os.getenv("SECRETARIA_WA_IDIOMA", "es"))

    @property
    def activo(self) -> bool:
        return bool(self.token and self.phone_id)

    def _cab(self) -> dict:
        return {"Authorization": f"Bearer {self.token}"}

    async def mandar(self, para: str, mensaje: dict) -> bool:
        cuerpo = {"messaging_product": "whatsapp", "to": a_wa(para), **mensaje}
        self.enviados.append(cuerpo)
        self.enviados[:] = self.enviados[-50:]
        try:
            r = await self.http.post(f"{GRAPH}/{self.version}/{self.phone_id}/messages", headers=self._cab(),
                                     json=cuerpo)
            if r.status_code >= 400:
                logger.error(f"WhatsApp Meta rechazó ({mensaje.get('type')} a ...{a_wa(para)[-3:]}): "
                             f"{r.status_code} {r.text[:300]}")
                return False
            return True
        except Exception as e:
            logger.error(f"WhatsApp Meta no respondió: {e}")
            return False

    async def subir(self, contenido: bytes, mime: str, nombre: str = "archivo") -> str:
        try:
            r = await self.http.post(f"{GRAPH}/{self.version}/{self.phone_id}/media", headers=self._cab(),
                                     data={"messaging_product": "whatsapp", "type": mime},
                                     files={"file": (nombre, contenido, mime)})
            r.raise_for_status()
            return r.json().get("id", "")
        except Exception as e:
            logger.error(f"WhatsApp Meta: no pude subir {mime}: {e}")
            return ""

    async def bajar(self, media_id: str) -> tuple[bytes, str]:
        """Nota de voz o foto que mandó el cliente: primero se pide la URL y luego el archivo (con el token)."""
        r = await self.http.get(f"{GRAPH}/{self.version}/{media_id}", headers=self._cab())
        r.raise_for_status()
        info = r.json()
        a = await self.http.get(info["url"], headers=self._cab())
        a.raise_for_status()
        return a.content, (info.get("mime_type") or a.headers.get("content-type", "")).split(";")[0].strip()

    # ---------------- salida ----------------

    async def _plantilla(self, nombre: str, variables: list, cabecera: str = "", bajar_ruta=None) -> dict:
        componentes = []
        if cabecera and bajar_ruta:
            contenido = await bajar_ruta(cabecera)
            media = await self.subir(contenido, "image/png", "imagen.png") if contenido else ""
            if media:
                componentes.append({"type": "header", "parameters": [{"type": "image", "image": {"id": media}}]})
        componentes.append({"type": "body", "parameters": [{"type": "text", "text": plano(str(v))} for v in variables]})
        return {"type": "template", "template": {"name": nombre, "language": {"code": self.idioma},
                                                 "components": componentes}}

    async def entregar(self, e: salida.Envio, ventana: bool, bajar_ruta=None) -> int:
        """Manda un envío. Devuelve cuántos mensajes salieron bien."""
        if not e.para:
            logger.warning(f"WhatsApp: {e.evento} sin número de destino ({e.rol}); no se manda")
            return 0
        if e.plantilla or not ventana:
            nombre, variables, cabecera = e.datos.get("_plantilla") or ("", [e.texto], "")
            nombre = nombre or (self.plantilla_tercero if e.rol == "tercero" else self.plantilla)
            return int(await self.mandar(e.para, await self._plantilla(nombre, variables, cabecera, bajar_ruta)))
        ok = 0
        texto = (e.texto or "")[:MAX_TEXTO]
        botones = [str(b) for b in e.botones][:3]
        botones_ok = botones and all(len(b) <= 20 for b in botones) and len(texto) <= 1024
        if e.imagen and bajar_ruta:
            contenido = await bajar_ruta(e.imagen)
            media = await self.subir(contenido, "image/png", "imagen.png") if contenido else ""
            if media:
                pie = texto if (len(texto) <= MAX_PIE and not botones_ok) else ""
                ok += await self.mandar(e.para, {"type": "image", "image": {"id": media, **({"caption": pie} if pie else {})}})
                if pie:
                    texto = ""
        if botones_ok:
            ok += await self.mandar(e.para, {"type": "interactive", "interactive": {
                "type": "button", "body": {"text": texto or "¿Qué hacemos?"},
                "action": {"buttons": [{"type": "reply", "reply": {"id": f"b{i}", "title": b}}
                                       for i, b in enumerate(botones)]}}})
        elif texto:
            if botones:   # más de 3 o muy largos: van escritos
                texto += "\n\n" + "\n".join(f"• {b}" for b in e.botones)
            ok += await self.mandar(e.para, {"type": "text", "text": {"body": texto[:MAX_TEXTO]}})
        if e.voz:
            ruta = e.voz if e.voz.endswith(".ogg") and os.path.exists(e.voz) else ""
            if not ruta:
                from . import aviso_voz
                ruta = await aviso_voz.sintetizar(e.voz, e.datos.get("_voz_piper", ""))
            if ruta and os.path.exists(ruta):
                with open(ruta, "rb") as fh:
                    media = await self.subir(fh.read(), "audio/ogg", "nota.ogg")
                if media:
                    ok += await self.mandar(e.para, {"type": "audio", "audio": {"id": media}})
        return ok


class Puente:
    """Une los avisos del servidor y los mensajes que llegan con el WhatsApp de Meta."""

    def __init__(self, meta: WhatsAppMeta, libreta, interno: httpx.AsyncClient, central=None):
        self.meta, self.libreta, self.interno = meta, libreta, interno
        self.central = central          # quien marca por teléfono (timbrazo, «llámala y dile»)
        self._vistos: OrderedDict[str, None] = OrderedDict()
        # Quién nos escribió hoy sin ser cliente activo (prueba la demo, está pagando, vendedor): Meta también le
        # abre la ventana de 24 h. Si el servidor se reinicia se olvida y sale con plantilla, que siempre vale.
        self._escribio: dict[str, datetime] = {}

    async def bajar_ruta(self, ruta: str) -> bytes:
        try:
            r = await self.interno.get(ruta)
            return r.content if r.status_code == 200 else b""
        except Exception as e:
            logger.warning(f"WhatsApp: no pude sacar {ruta}: {e}")
            return b""

    async def al_aviso(self, evento: str, datos: dict) -> None:
        if not evento.startswith("secretaria_"):
            return
        ficha = await self.libreta.ficha(datos.get("cliente_id", "")) if datos.get("cliente_id") else None
        from .resumen import ventana_abierta
        ahora = datetime.now(LIMA)
        for e in salida.armar(evento, datos, ficha):
            if e.rol == "central":
                if self.central:
                    await self.central(e)
                else:
                    logger.info(f"[central sin marcador] {e.evento} → ...{a_wa(e.para)[-3:]}")
                continue
            if e.rol not in salida.ROLES_WHATSAPP or not self.meta.activo:
                continue
            if e.rol == "admin":
                e.para = salida.numero_admin()
            if ficha and e.voz and not e.voz.endswith(".ogg"):
                e.datos = {**e.datos, "_voz_piper": asistente.voz_piper(ficha)}
            ventana = (e.rol == "jefe" and ficha is not None and ventana_abierta(ficha, ahora)) or (
                e.rol in ("jefe", "vendedor") and self._escribio_hoy(e.para, ahora))
            if e.plantilla or not ventana:
                e.datos = {**e.datos, "_plantilla": await variables_plantilla(e, ficha, self.libreta, ahora)}
            await self.meta.entregar(e, ventana, self.bajar_ruta)

    # ---------------- entrada ----------------

    def _escribio_hoy(self, celular: str, ahora: datetime) -> bool:
        cuando = self._escribio.get(a_wa(celular))
        return cuando is not None and ahora - cuando < timedelta(hours=24)

    def _anotar_escribio(self, celular: str, ahora: datetime) -> None:
        self._escribio = {c: t for c, t in self._escribio.items() if ahora - t < timedelta(hours=24)}
        self._escribio[a_wa(celular)] = ahora

    def _nuevo(self, mid: str) -> bool:
        if not mid or mid in self._vistos:
            return not mid
        self._vistos[mid] = None
        while len(self._vistos) > 500:
            self._vistos.popitem(last=False)
        return True

    async def _quien(self, celular: str):
        from app.almacen import normalizar
        from . import cobro
        hallados = cobro.identificar(await self.libreta.todas_las_fichas(), celular=celular)
        hallados = [f for f in hallados if normalizar(f.movil or "")[-9:] == normalizar(celular)[-9:]]
        if len(hallados) == 1:
            return "jefe", hallados[0]
        cel = normalizar(celular)
        if any(v.activo and normalizar(v.celular) == cel for v in await self.libreta.todos_los_vendedores()):
            return "vendedor", None
        return "nuevo", None

    async def recibir(self, cuerpo: dict) -> int:
        """Procesa el webhook de Meta. Devuelve cuántos mensajes atendió."""
        n = 0
        for entrada in cuerpo.get("entry", []):
            for cambio in entrada.get("changes", []):
                v = cambio.get("value", {})
                if self.meta.phone_id and v.get("metadata", {}).get("phone_number_id") != self.meta.phone_id:
                    continue   # otro número (p. ej. el de Aduana)
                for m in v.get("messages", []):
                    if not self._nuevo(m.get("id", "")):
                        continue   # Meta reintenta: no contestar dos veces
                    try:
                        await self._atender(m)
                        n += 1
                    except Exception as e:
                        logger.exception(f"WhatsApp entrante falló: {e}")
        return n

    async def _atender(self, m: dict) -> None:
        de, tipo = m.get("from", ""), m.get("type", "")
        self._anotar_escribio(de, datetime.now(LIMA))
        rol, ficha = await self._quien(de)
        texto = ""
        if tipo == "text":
            texto = m.get("text", {}).get("body", "")
        elif tipo == "interactive":
            i = m.get("interactive", {})
            texto = (i.get("button_reply") or i.get("list_reply") or {}).get("title", "")
        elif tipo == "button":   # botón de una plantilla («Ver detalle», «Configurar»)
            texto = m.get("button", {}).get("text", "")
            texto = BOTONES_PLANTILLA.get(texto.strip().lower(), texto)
        r = None
        if tipo == "audio" and rol == "jefe":
            audio, mime = await self.meta.bajar(m["audio"]["id"])
            r = await self.interno.post("/secretaria/nota-voz", params={"cliente_id": ficha.cliente_id},
                                        content=audio, headers={"content-type": mime})
        elif tipo == "image":
            foto, mime = await self.meta.bajar(m["image"]["id"])
            r = await self.interno.post("/secretaria/documento", params={"celular": de[-9:]}, content=foto,
                                        headers={"content-type": mime})
        elif texto and rol == "jefe":
            r = await self.interno.post("/secretaria/whatsapp", json={"cliente_id": ficha.cliente_id, "texto": texto})
        elif texto:
            ruta = "/secretaria/vendedor/whatsapp" if rol == "vendedor" else "/secretaria/nuevo/whatsapp"
            r = await self.interno.post(ruta, json={"celular": de[-9:], "texto": texto})
        if r is None:
            aviso = ("Por ahora leo mensajes escritos, notas de voz y fotos." if rol == "jefe"
                     else "Por ahora solo leo mensajes escritos y fotos.")
            await self.meta.entregar(salida.Envio("jefe", de, aviso), True)
            return
        if r.status_code >= 400:
            logger.warning(f"WhatsApp entrante: {r.request.url.path} dio {r.status_code} {r.text[:200]}")
            await self.meta.entregar(salida.Envio("jefe", de, "Disculpe, no pude procesar eso. Inténtelo otra vez "
                                                              "en un momento."), True)
            return
        d = r.json()
        voz = d.get("voz", "")
        datos = {"_voz_piper": asistente.voz_piper(ficha)} if ficha else {}
        await self.meta.entregar(salida.Envio("jefe", de, d.get("respuesta", ""), imagen=d.get("imagen", ""),
                                              botones=list(d.get("botones") or []), voz=voz, datos=datos),
                                 True, self.bajar_ruta)
        if d.get("reenviar"):
            rv = d["reenviar"]
            await self.meta.entregar(salida.Envio("jefe", de, rv.get("texto", ""), imagen=rv.get("imagen", "")),
                                     True, self.bajar_ruta)


def leer_reenvio(cuerpo: dict, secreto: str) -> dict:
    """Lo que manda n8n: {"crudo_b64": ..., "firma": "sha256=..."}. Sin firma válida no se acepta nada."""
    try:
        crudo = base64.b64decode(cuerpo.get("crudo_b64", ""), validate=True)
    except Exception:
        raise ValueError("cuerpo ilegible")
    if not firma_valida(secreto, crudo, cuerpo.get("firma", "")):
        raise PermissionError("firma de Meta inválida")
    return json.loads(crudo)
