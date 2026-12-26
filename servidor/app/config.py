"""Configuración leída de variables de entorno (.env)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

from comun.grabaciones import cifrador

load_dotenv()


def _lista(nombre: str) -> list[str]:
    return [x.strip() for x in os.getenv(nombre, "").split(",") if x.strip()]


# PNP 105, SAMU 106, Bomberos 116, EsSalud 117, Minsa 113, Defensa Civil 115,
# Policía de Carreteras 110, Línea 100, 911 (central única en implementación).
EMERGENCIAS_PERU = ("105", "106", "116", "117", "113", "115", "110", "100", "911")

# Topes que la API de ajustes no deja pasar (cuidan la plata y el corte duro).
TOPE_MINUTOS_TROLEO = 1.5


# Cabeceras que Asterisk manda en el INVITE y que el código lee. pipecat solo entrega
# las que se nombran aquí (sin esto, X-Secretaria-Cliente llegaba vacía).
CABECERAS_SIP = ("X-Aduana-Origen", "X-Aduana-Diversion", "X-Aduana-History", "X-Aduana-Llamada",
                 "X-Aduana-Restante", "X-Secretaria-Cliente", "X-Secretaria-Vuelta")


@dataclass
class Config:
    # IA
    google_api_key: str = os.getenv("GOOGLE_API_KEY", "")
    modelo_gemini: str = os.getenv("GEMINI_MODEL", "models/gemini-3.8-live")
    idioma: str = os.getenv("GEMINI_LANGUAGE", "es-US")

    # SIP: el bot se registra como extensión en Asterisk
    sip_usuario: str = os.getenv("SIP_USER", "bot")
    sip_password: str = os.getenv("SIP_PASSWORD", "")
    sip_dominio: str = os.getenv("SIP_DOMAIN", "127.0.0.1")
    sip_puerto_local: int = int(os.getenv("SIP_LOCAL_PORT", "5070"))
    llamadas_simultaneas: int = int(os.getenv("MAX_CALLS", "2"))
    destino_transferencia: str = os.getenv("TRANSFER_URI", "sip:titular@127.0.0.1")

    # Línea del titular (la de prueba de Héctor). Los demás clientes salen de las ventas (clientes.py)
    titular_id: str = os.getenv("OWNER_ID", "titular-1")
    titular_nombre: str = os.getenv("OWNER_NAME", "el titular")
    # Celular del titular: se busca en la cabecera Diversion/History-Info.
    telefono_titular: str = os.getenv("OWNER_PHONE", "")
    # A qué celular se pasan SUS llamadas; el de los demás clientes sale de su cuenta (clientes.py).
    movil_titular: str = os.getenv("MOVIL_TITULAR", "") or os.getenv("OWNER_PHONE", "")
    personaje: str = os.getenv("PERSONAJE", "teofilo")
    nivel_picardia: int = int(os.getenv("NIVEL_PICARDIA", "0"))
    trolear_cobranza: bool = os.getenv("TROLEAR_COBRANZA", "true").lower() == "true"
    trolear_spam: bool = os.getenv("TROLEAR_SPAM", "true").lower() == "true"
    minutos_max_troleo: float = float(os.getenv("MINUTOS_MAX_TROLEO", "1"))
    # Corte duro: ninguna llamada atendida por el bot dura más que esto (salvo si se transfiere).
    segundos_corte_duro: int = int(os.getenv("SEGUNDOS_CORTE_DURO", "60"))
    segundos_sala_espera: int = int(os.getenv("SEGUNDOS_SALA_ESPERA", "20"))
    lista_blanca: list[str] = field(default_factory=lambda: _lista("LISTA_BLANCA"))
    lista_negra: list[str] = field(default_factory=lambda: _lista("LISTA_NEGRA"))
    # Números de emergencia de Perú: siempre pasan al titular, nunca se trolean.
    emergencias: list[str] = field(default_factory=lambda: _lista("EMERGENCIAS") or list(EMERGENCIAS_PERU))
    palabras_permitidas: list[str] = field(default_factory=lambda: _lista("PALABRAS_PERMITIDAS"))
    palabras_bloqueadas: list[str] = field(default_factory=lambda: _lista("PALABRAS_BLOQUEADAS"))

    # Datos y avisos
    supabase_url: str = os.getenv("SUPABASE_URL", "")
    supabase_key: str = os.getenv("SUPABASE_SERVICE_KEY", "")
    # Secretaria VIP es otro negocio: su base es otro proyecto de Supabase, con su propia clave.
    secretaria_supabase_url: str = os.getenv("SECRETARIA_SUPABASE_URL", "")
    secretaria_supabase_key: str = os.getenv("SECRETARIA_SUPABASE_SERVICE_KEY", "")
    n8n_webhook: str = os.getenv("N8N_WEBHOOK_URL", "")
    # Va en la cabecera X-Aduana-Clave; en n8n: Webhook → Authentication → Header Auth con esta misma clave.
    n8n_clave: str = os.getenv("N8N_CLAVE", "")
    # Clave maestra: solo n8n y el servidor. La del celular es APP_TOKEN, que no aprueba audios, no
    # decide llamadas ni toca Secretaria VIP. Vacía = la app sigue usando API_TOKEN (cambiarlo antes de vender).
    api_token: str = os.getenv("API_TOKEN", "")
    app_token: str = os.getenv("APP_TOKEN", "")
    # La API escucha solo dentro del VPS; afuera se publica por HTTPS (Caddy, puerto 443).
    api_host: str = os.getenv("API_HOST", "127.0.0.1")
    api_puerto: int = int(os.getenv("API_PORT", "8080"))
    # IP(s) del proxy web (Caddy) separadas por coma: solo a él se le cree quién es el visitante.
    proxy_confiable: str = os.getenv("PROXY_CONFIABLE", "127.0.0.1")
    carpeta_grabaciones: str = os.getenv("RECORDINGS_DIR", "grabaciones")
    # Servicio post-llamada (transcribe + pito + revisión). Vacío = apagado.
    postllamada_url: str = os.getenv("POSTLLAMADA_URL", "")

    # Planes de Aduana (planes.py). Sin Supabase se guardan en este archivo.
    planes_guardado: str = os.getenv("PLANES_GUARDADO", "datos/planes.json")
    # Personaje y listas que cada cliente eligió en su app (clientes.py). Sin Supabase, en este archivo.
    ajustes_guardado: str = os.getenv("AJUSTES_GUARDADO", "datos/ajustes.json")
    # Clave SOLO para confirmar pagos (/plan/activar). Nunca va en la app. Vacía = nadie activa.
    planes_token: str = os.getenv("PLANES_TOKEN", "")

    # Venta con vendedores (ventas.py). Sin Supabase se guarda en este archivo.
    ventas_guardado: str = os.getenv("VENTAS_GUARDADO", "datos/ventas.json")
    aduana_yape_numero: str = os.getenv("ADUANA_YAPE_NUMERO", "")     # a dónde yapea el cliente
    aduana_yape_titular: str = os.getenv("ADUANA_YAPE_TITULAR", "")
    aduana_app_url: str = os.getenv("ADUANA_APP_URL", "")             # enlace de descarga de la app
    # Número de la Aduana al que el cliente desvía sus llamadas; la app lo recibe al activarse.
    numero_aduana: str = os.getenv("NUMERO_ADUANA", "")

    # Secretaria VIP (ver secretaria/LEEME.md). 0 ranuras = apagada.
    secretaria_ranuras: int = int(os.getenv("SECRETARIA_RANURAS", "0"))
    secretario_ranuras: int = int(os.getenv("SECRETARIO_RANURAS", "0"))  # voz de hombre
    # Abuelitos grabados con turnos de verdad (app/abuelos.py, extensión SIP «abuelos»).
    # Llamadas de abuelitos a la vez (sin IA, casi no gastan). Si están todas ocupadas, Asterisk pone la
    # escena grabada vieja que NO escucha (robot 19-dic: 4 de 160 llamadas). Subir con los clientes.
    abuelos_ranuras: int = int(os.getenv("ABUELOS_RANURAS", "4"))
    # Interfaz de red del motor SIP. Vacío = la que elija el sistema (en el VPS sale con la
    # IP pública; pjsip.conf la acepta para bot/secretaria). "lo" NO sirve: baresip no registra.
    sip_interfaz: str = os.getenv("SIP_INTERFAZ", "")
    # Sin Supabase, las fichas de los clientes se leen de este JSON.
    secretaria_fichas: str = os.getenv("SECRETARIA_FICHAS", "secretaria/fichas_ejemplo.json")
    # Sin Supabase: dónde se guardan las fichas para que la configuración no se pierda al reiniciar
    secretaria_guardado: str = os.getenv("SECRETARIA_GUARDADO", "")
    secretaria_numero: str = os.getenv("SECRETARIA_NUMERO", "")    # al que el cliente llama para configurarla
    # Ficha que atiende a quien llama al número de Secretaria VIP sin ser cliente (demo en vivo).
    # Vacío = esas llamadas se cuelgan (Aduana nunca atiende el número de Secretaria).
    secretaria_demo_cliente: str = os.getenv("SECRETARIA_DEMO_CLIENTE", "")
    secretaria_app_url: str = os.getenv("SECRETARIA_APP_URL", "")  # enlace de descarga de la app
    # Dirección pública (HTTPS) para el enlace del calendario: https://secretaria.paenchanchar.com
    secretaria_url_publica: str = os.getenv("SECRETARIA_URL_PUBLICA", "")
    # WhatsApp de la empresa (para el enlace de recomendación wa.me)
    secretaria_whatsapp: str = os.getenv("SECRETARIA_WHATSAPP", "")
    # Cuando exista la app: enlace de Play Store; el enlace «Recomiéndame» llevará ahí (Héctor 23:42)
    secretaria_url_descarga: str = os.getenv("SECRETARIA_URL_DESCARGA", "")

    # App de Secretaria VIP fuera de Play Store (docs/seguridad-apk.md).
    # Carpeta con secretaria-vip.apk y version.json (los deja herramientas/publicar_apk.sh).
    descargas_dir: str = os.getenv("DESCARGAS_DIR", "descargas")
    # Secreto del servidor para guardar los códigos de WhatsApp solo como huella (32+ caracteres).
    app_pimienta: str = os.getenv("APP_PIMIENTA", "")
    # Clave SOLO para el celular de cobro (Notification Forwarder → /secretaria/yape/aviso).
    yape_token: str = os.getenv("YAPE_TOKEN", "")

    def revisar_claves(self) -> list[str]:
        """Lo que hay que arreglar en el .env antes de vender. Nunca muestra las claves."""
        claves = {"API_TOKEN": self.api_token, "APP_TOKEN": self.app_token,
                  "PLANES_TOKEN": self.planes_token, "YAPE_TOKEN": self.yape_token}
        malas = [f"{k} es corta: usa 32 letras o más" for k, v in claves.items() if v and len(v) < 32]
        puestas = [k for k, v in claves.items() if v]
        malas += [f"{a} y {b} son iguales: cada una debe ser distinta" for i, a in enumerate(puestas)
                  for b in puestas[i + 1:] if claves[a] == claves[b]]
        if not self.app_token:
            malas.append("falta APP_TOKEN: el celular está usando la clave maestra del servidor")
        if cifrador() is None:
            malas.append("falta GRABACIONES_CLAVE (o no es válida): no se guarda ninguna grabación")
        if os.getenv("CLAVE_PRUEBA"):
            malas.append("CLAVE_PRUEBA sigue puesta: bórrala al terminar las llamadas de ensayo")
        return malas

    def ajustes_sip(self) -> dict:
        """Ajustes que TODAS las conexiones SIP del proceso deben compartir.

        pipecat arranca un solo motor SIP (baresip) por proceso: puerto, interfaz y
        tope de llamadas son de todo el proceso, no de cada ranura. Si una ranura
        pide otros valores, pipecat la tumba ("SIP runtime is already up...").
        """
        total = (self.llamadas_simultaneas + self.secretaria_ranuras + self.secretario_ranuras
                 + self.abuelos_ranuras)
        return {"net_interface": self.sip_interfaz or None, "sip_port": self.sip_puerto_local,
                "expose_headers": CABECERAS_SIP,
                "max_concurrent_calls": max(2, total),
                # Sin registro: Asterisk tiene la dirección fija de cada extensión (pjsip.conf). Con registro, el
                # contacto compartido por las ranuras se perdía entre llamadas (robot 20-dic: 6 de cada 10 al buzón).
                "reg_interval": 0}


config = Config()
