"""Google Calendar de verdad (Héctor 19-dic: cerrar las 21 básicas de EE. UU.).

Hasta hoy la secretaria solo publicaba un calendario .ics de SOLO LECTURA (calendario.py): Google lo
refresca cada varias horas y la secretaria no veía los compromisos que el profesional anota él mismo.
Con esto, si el cliente conecta su Google Calendar (un toque, una vez):

  1. Antes de ofrecer horas, la secretaria pregunta a Google qué horas tiene OCUPADAS (freeBusy) y no las
     ofrece. Así no le agenda una cita encima de su almuerzo o de su audiencia.
  2. Cada cita que agenda aparece AL INSTANTE en su Google Calendar («por confirmar» si la consulta).
     Si él la confirma, se quita el «por confirmar»; si dice que no, se borra.

Llamada directa a la API de Google (sin n8n): son 4 llamadas HTTP, con timeout corto, y si Google no
responde la secretaria sigue con su propia agenda (nunca se cae una llamada por esto).

Permisos que pide (los más chicos posibles):
  - calendar.events.owned : crear/cambiar/borrar eventos en SUS calendarios (no ve los compartidos).
  - calendar.freebusy     : ver solo si una hora está ocupada (NO ve títulos ni detalles).

Privacidad (Ley 29733): el token de Google se guarda CIFRADO (Fernet) con SECRETARIA_CLAVE_GOOGLE del .env;
sin esa clave la función queda apagada (nunca se guarda en claro). En Google solo va el nombre de quien pidió
la cita y el motivo; los datos de salud de recetas no van (igual que en el .ics).

.env necesario:
  GOOGLE_OAUTH_CLIENT_ID, GOOGLE_OAUTH_CLIENT_SECRET  (Google Cloud → Credenciales → ID de cliente OAuth, web)
  SECRETARIA_CLAVE_GOOGLE    (python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
  SECRETARIA_URL_PUBLICA     (https://secretaria.paenchanchar.com) → URI de redirección: <url>/secretaria/google/vuelta
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time
from datetime import datetime, timezone
from urllib.parse import urlencode

import httpx
from loguru import logger

from .modelos import Cita, Ficha

ALCANCES = ("https://www.googleapis.com/auth/calendar.events.owned "
            "https://www.googleapis.com/auth/calendar.freebusy")
URL_AUTORIZAR = "https://accounts.google.com/o/oauth2/v2/auth"
URL_TOKEN = "https://oauth2.googleapis.com/token"
URL_REVOCAR = "https://oauth2.googleapis.com/revoke"
URL_API = "https://www.googleapis.com/calendar/v3"
TIMEOUT_S = float(os.getenv("SECRETARIA_GOOGLE_TIMEOUT_S", "3"))   # en plena llamada no se espera más
VIGENCIA_ENLACE_S = 24 * 3600     # el enlace «conectar Google» que llega por WhatsApp vale 24 h
TZ = "America/Lima"


def _cfg() -> dict:
    return {"id": os.getenv("GOOGLE_OAUTH_CLIENT_ID", ""), "secreto": os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", ""),
            "clave": os.getenv("SECRETARIA_CLAVE_GOOGLE", ""), "url": os.getenv("SECRETARIA_URL_PUBLICA", "")}


def disponible() -> bool:
    """Todo lo necesario está en el .env (si no, se sigue ofreciendo solo el .ics)."""
    c = _cfg()
    return bool(c["id"] and c["secreto"] and c["clave"] and c["url"].startswith("https://"))


def conectado(f: Ficha) -> bool:
    return bool(f.google_token) and disponible()


def redireccion() -> str:
    return _cfg()["url"].rstrip("/") + "/secretaria/google/vuelta"


# ---------------- token cifrado ----------------

def _fernet():
    from cryptography.fernet import Fernet
    return Fernet(_cfg()["clave"].encode())


def cifrar(token: str) -> str:
    return _fernet().encrypt(token.encode()).decode()


def descifrar(guardado: str) -> str:
    from cryptography.fernet import InvalidToken
    try:
        return _fernet().decrypt(guardado.encode()).decode()
    except (InvalidToken, ValueError):
        return ""


# ---------------- enlace firmado (WhatsApp → Google → vuelta) ----------------

def _firma(texto: str, secreto: str) -> str:
    return hmac.new((secreto or "sin-clave").encode(), f"google:{texto}".encode(), hashlib.sha256).hexdigest()[:32]


def estado_firmado(cliente_id: str, secreto: str, ahora: float | None = None) -> str:
    """cliente + vencimiento + firma, en base64. Nadie puede conectar SU Google a la ficha de otro."""
    vence = int((ahora or time.time()) + VIGENCIA_ENLACE_S)
    cuerpo = f"{cliente_id}|{vence}"
    return base64.urlsafe_b64encode(f"{cuerpo}|{_firma(cuerpo, secreto)}".encode()).decode().rstrip("=")


def leer_estado(estado: str, secreto: str, ahora: float | None = None) -> str:
    """El cliente_id si la firma es buena y no venció; '' si no."""
    if not secreto:   # sin API_TOKEN en el .env no se firma nada
        return ""
    try:
        crudo = base64.urlsafe_b64decode(estado + "=" * (-len(estado) % 4)).decode()
        cliente_id, vence, firma = crudo.rsplit("|", 2)
    except ValueError:   # base64 roto, texto no UTF-8 o sin las 3 partes
        return ""
    if not hmac.compare_digest(firma, _firma(f"{cliente_id}|{vence}", secreto)):
        return ""
    if not vence.isdigit() or int(vence) < (ahora or time.time()):
        return ""
    return cliente_id


def enlace_conectar(cliente_id: str, secreto: str) -> str:
    """El enlace que se manda por WhatsApp. Abre nuestra página, que lleva a Google."""
    return f"{_cfg()['url'].rstrip('/')}/secretaria/google/conectar?e={estado_firmado(cliente_id, secreto)}"


def url_google(estado: str) -> str:
    return URL_AUTORIZAR + "?" + urlencode({
        "client_id": _cfg()["id"], "redirect_uri": redireccion(), "response_type": "code", "scope": ALCANCES,
        "access_type": "offline", "prompt": "consent", "include_granted_scopes": "false", "state": estado})


# ---------------- OAuth ----------------

_accesos: dict[str, tuple[str, float]] = {}   # cliente_id → (access_token, vence): solo en memoria


async def canjear_codigo(codigo: str) -> str:
    """Código de Google → refresh token (cifrado, listo para guardar en la ficha). '' si falló."""
    c = _cfg()
    async with _cliente_http(10) as h:
        r = await h.post(URL_TOKEN, data={"code": codigo, "client_id": c["id"], "client_secret": c["secreto"],
                                          "redirect_uri": redireccion(), "grant_type": "authorization_code"})
    if r.status_code != 200:
        logger.warning(f"Google Calendar: no se pudo canjear el código ({r.status_code})")
        return ""
    d = r.json()
    if not d.get("refresh_token"):
        return ""
    if "calendar.events.owned" not in d.get("scope", "") or "calendar.freebusy" not in d.get("scope", ""):
        return ""   # destildó un permiso: sin los dos no sirve
    return cifrar(d["refresh_token"])


async def _acceso(f: Ficha, h: httpx.AsyncClient) -> str:
    guardado = _accesos.get(f.cliente_id)
    if guardado and guardado[1] > time.time() + 60:
        return guardado[0]
    refresh = descifrar(f.google_token)
    if not refresh:
        return ""
    c = _cfg()
    r = await h.post(URL_TOKEN, data={"refresh_token": refresh, "client_id": c["id"], "client_secret": c["secreto"],
                                      "grant_type": "refresh_token"})
    if r.status_code != 200:
        # invalid_grant = el cliente quitó el permiso en su cuenta de Google
        logger.warning(f"Google Calendar: token no renovado para {f.cliente_id} ({r.status_code})")
        return ""
    d = r.json()
    _accesos[f.cliente_id] = (d["access_token"], time.time() + int(d.get("expires_in", 3600)))
    return d["access_token"]


async def revocar(f: Ficha):
    """«Desconectar Google»: se revoca en Google y se borra de la ficha (el que llama guarda la ficha)."""
    refresh = descifrar(f.google_token) if f.google_token else ""
    f.google_token, f.google_desde = "", ""
    _accesos.pop(f.cliente_id, None)
    if refresh:
        try:
            async with _cliente_http() as h:
                await h.post(URL_REVOCAR, data={"token": refresh})
        except httpx.HTTPError:
            pass


# ---------------- lo que usa la agenda ----------------

def _cliente_http(timeout: float = 0) -> httpx.AsyncClient:
    """Las pruebas lo cambian por uno con respuestas falsas."""
    return httpx.AsyncClient(timeout=timeout or TIMEOUT_S)


async def ocupado(f: Ficha, desde: datetime, hasta: datetime) -> list[Cita]:
    """Las horas ocupadas en su Google Calendar como «citas» sin nombre (para no ofrecerlas). [] si no se pudo."""
    if not conectado(f):
        return []
    try:
        async with _cliente_http() as h:
            token = await _acceso(f, h)
            if not token:
                return []
            r = await h.post(f"{URL_API}/freeBusy", headers={"Authorization": f"Bearer {token}"}, json={
                "timeMin": desde.astimezone(timezone.utc).isoformat(), "timeMax": hasta.astimezone(timezone.utc).isoformat(),
                "timeZone": TZ, "items": [{"id": f.google_calendario or "primary"}]})
        if r.status_code != 200:
            logger.warning(f"Google Calendar: freeBusy {r.status_code} para {f.cliente_id}")
            return []
        cal = next(iter(r.json().get("calendars", {}).values()), {})
        return [Cita(f.cliente_id, _fecha(b["start"]), _fecha(b["end"]), nombre="(ocupado en Google)")
                for b in cal.get("busy", [])]
    except (httpx.HTTPError, ValueError, KeyError) as e:
        logger.warning(f"Google Calendar: sin respuesta ({type(e).__name__}); se usa solo la agenda propia")
        return []


def id_evento(f: Ficha, cita_id: str) -> str:
    """Id fijo para cada cita (Google acepta ids propios en base32hex: 0-9 y a-v). Así no hay que guardarlo."""
    return "svip" + hashlib.sha256(f"{f.cliente_id}:{cita_id}".encode()).hexdigest()[:28]


def evento(f: Ficha, c: Cita, por_confirmar: bool) -> dict:
    from .modelos import una_cita
    cual = una_cita(f).split()[1].capitalize()
    titulo = f"{cual}: {c.nombre}" + (" (por confirmar)" if por_confirmar else "")
    detalle = [x for x in (c.motivo and f"Motivo: {c.motivo}", c.telefono and f"Teléfono: {c.telefono}") if x]
    return {"id": id_evento(f, c.id), "summary": titulo,
            "description": "\n".join(detalle + ["Agendada por su Secretaria VIP."]),
            "start": {"dateTime": c.inicio.isoformat(), "timeZone": TZ},
            "end": {"dateTime": c.fin.isoformat(), "timeZone": TZ},
            "reminders": {"useDefault": True}}


async def _pedir(f: Ficha, metodo: str, ruta: str, cuerpo: dict | None = None) -> int:
    if not conectado(f):
        return 0
    try:
        async with _cliente_http() as h:
            token = await _acceso(f, h)
            if not token:
                return 0
            cal = f.google_calendario or "primary"
            r = await h.request(metodo, f"{URL_API}/calendars/{cal}/events{ruta}",
                                headers={"Authorization": f"Bearer {token}"}, json=cuerpo)
            return r.status_code
    except httpx.HTTPError as e:
        logger.warning(f"Google Calendar: {metodo} falló ({type(e).__name__})")
        return 0


async def poner_cita(f: Ficha, c: Cita, por_confirmar: bool) -> bool:
    """Crea (o actualiza, si ya existe) la cita en su Google Calendar."""
    ev = evento(f, c, por_confirmar)
    st = await _pedir(f, "POST", "", ev)
    if st == 409:   # ya existía (confirmación): se actualiza
        st = await _pedir(f, "PUT", f"/{ev['id']}", ev)
    return 200 <= st < 300


async def quitar_cita(f: Ficha, cita_id: str) -> bool:
    st = await _pedir(f, "DELETE", f"/{id_evento(f, cita_id)}", None)
    return st in (200, 204, 404, 410)


def _fecha(t: str) -> datetime:
    return datetime.fromisoformat(t.replace("Z", "+00:00"))


def textos(f: Ficha, enlace: str) -> str:
    """Lo que se le contesta por WhatsApp cuando escribe «conectar google»."""
    return ("📅 Para que yo vea sus horas ocupadas y le ponga cada cita en su Google Calendar al instante, toque "
            f"este enlace y acepte (vale 24 horas):\n{enlace}\n\nSolo veo si una hora está ocupada, no qué tiene "
            "anotado. Para desconectarlo, escríbame «desconectar google».")


def guardar_conexion(f: Ficha, token_cifrado: str, ahora: datetime) -> None:
    f.google_token = token_cifrado
    f.google_calendario = f.google_calendario or "primary"
    f.google_desde = ahora.isoformat()

