# Aduana IA — versión 0.1

Filtro de llamadas con IA para Perú. Los desconocidos pasan por una "aduana": la IA contesta, pregunta quién es y para qué llama, y decide. Si son clientes o conocidos, te pasa la llamada. Si son telemarketing, estafas o cobranza insistente, los trolea un personaje peruano. Nunca insulta.

## Cómo funciona

```
Te llaman
 └─ App Android (Capa 1, en tu celular, costo S/ 0)
     ├─ contacto o número de la Aduana → suena normal
     ├─ lista negra / serie 500 (opcional) → se corta en silencio
     └─ desconocido → se rechaza → tu operador lo desvía al número virtual
          └─ Asterisk (VPS) → Bot de voz (pipecat + Gemini Live)
               ├─ recepción: "¿con quién tengo el gusto y de qué se trata?"
               ├─ motor de puntaje 0–100 → acción
               │    ≤30 transferir · 31–60 Sala de Espera (WhatsApp ✅/❌)
               │    61+ buzón / escudo / 🏴‍☠️ Modo Pirata
               └─ n8n → WhatsApp (avisos, botones, resúmenes) · Supabase (reputación, grabaciones)
```

## Secretaria VIP (otro producto, mismo motor)

`servidor/secretaria/` es la secretaria virtual para profesionales: contesta, agenda citas,
toma mensajes y da recados por contacto. Usa el mismo Asterisk y el mismo portero: el portero
cuelga a los robots antes de que gasten minutos, y a las personas reales de un cliente con
Secretaria se las pasa a ella. Detalles en `servidor/secretaria/LEEME.md`. Apagada por defecto
(`SECRETARIA_RANURAS=0`).

## Qué hay en cada carpeta

| Carpeta | Qué es |
|---|---|
| `servidor/` | Bot de voz en Python: puntaje, personajes, Sala de Espera, grabación, API |
| `servidor/asterisk/` | Configuración de la central: troncal, extensión del bot, transferencia |
| `servidor/secretaria/` | Secretaria VIP: recados, agenda, minutos, cruce con el portero |
| `supabase/` | Tablas, función de reputación y vista de evidencia para INDECOPI |
| `n8n/` | Flujo para importar: avisos por WhatsApp y botones Sí/No |
| `android/` | App Kotlin: filtro de llamadas, desvíos, personajes y ajustes |

## Los 4 personajes del Modo Pirata

- **Don Teófilo**: jubilado medio sordo. Confunde todo y cuenta historias del ferrocarril.
- **La tía Chela**: chismosa. Le saca la vida al operador.
- **El Compadre Vendedor**: le da la vuelta y le vende al vendedor.
- **La señora confundida**: cree que el operador es su sobrino Jorgito.

Dos niveles de picardía: **Familiar** o **Criollo** (doble sentido leve, siempre sobre el personaje y nunca dirigido al operador).

**Reglas de oro**, escritas en el prompt: no insulta, no dice lisuras, no promete pagos, no da datos, no se hace pasar por el titular y deja el personaje si alguien dice que es una emergencia.

## Puesta en marcha

### Fase 0: pruebas (antes de todo)
1. Contratar un número virtual peruano (DID) con troncal SIP.
2. En tu celular, desviar "si ocupado" a ese número. La app trae el botón que marca el código.
3. Probar que el desvío funciona en tu operador y cuánto cuesta el minuto, y que la llamada transferida llega a tu celular.
4. Consultar con un abogado el aviso de grabación y la protección de datos personales (Ley 29733).

### Servidor (VPS)
```bash
cd servidor
cp .env.example .env          # llenar claves (troncal, números, IP pública)
python3 herramientas/armar_asterisk.py   # llena las plantillas de asterisk/ con el .env
docker compose up -d --build        # agrega --profile caddy si el VPS no tiene proxy web
```
- **Claves fuera de GitHub:** `asterisk/*.conf` son plantillas con huecos `<...>`. `armar_asterisk.py` los llena con el `.env` y deja el resultado en `asterisk/generado/` (ignorado por git; carpeta solo para root). Con `--revisar` solo dice qué falta, sin mostrar claves. Cada vez que cambies el `.env`, vuelve a correrlo y reinicia Asterisk.
- **Blindaje (día 1, antes de conectar la troncal):** `IP_TRONCAL=<ip del proveedor> bash seguridad/instalar.sh` (primero en modo prueba; luego con `APLICAR=si`). Mantiene abiertos los puertos que ya usan otros proyectos del VPS, abre 5060/UDP y 10000–10200/UDP **solo para la troncal**, deja el 8080 cerrado, instala Fail2Ban y el bouncer de CrowdSec. CrowdSec corre en el `docker compose` y lee `logs/asterisk/security`.
- **VPS compartido:** Aduana puede convivir con otros proyectos en el mismo VPS. Sus contenedores son propios y no tocan los de los demás. Antes de levantarla, revisa que nada más use 5060/UDP, 10000–10200/UDP ni 8080 (`ss -tulnp`).
- La API escucha solo en `127.0.0.1:8080`. Afuera se publica **solo por HTTPS (443)**: si el VPS ya tiene un proxy web, se le agrega el dominio `DOMINIO_API` apuntando a `127.0.0.1:8080`; si no, `docker compose --profile caddy up -d` levanta Caddy. Abre el 443/TCP (y el 80/TCP para que Caddy saque el certificado). **Nunca abras el 8080.** n8n y la app la llaman con el encabezado `X-Token`.

### Supabase
Ejecutar `supabase/001_aduana.sql` y luego `supabase/002_seguridad_evidencia.sql` en el SQL Editor (si ya corriste la 001 antes, corre solo la 002: cierra la fuga de la vista de evidencia). Para las bromas a contactos, ejecutar también `supabase/005_bromas_contactos.sql`. Se crean las tablas `llamadas` y `reportes`, la función `reputacion_numero`, la vista `evidencia_cobranza` y el bucket privado `grabaciones`.

### n8n
1. Importar `n8n/aduana_whatsapp.json`.
2. Llenar el bloque `CONF` en los dos nodos de código.
3. En Meta (WhatsApp Cloud API), poner como webhook `https://n8n.paenchanchar.com/webhook/aduana-whatsapp`.
4. En el `.env` del servidor: `N8N_WEBHOOK_URL=https://n8n.paenchanchar.com/webhook/aduana`.

### App Android
Abrir `android/` en Android Studio. También se puede instalar directo `AduanaIA-debug.apk` (versión de prueba).
1. Tocar "Hacer de Aduana mi filtro de llamadas" y "Permitir leer mis contactos".
2. Escribir el número de la Aduana y activar el desvío.
3. Elegir personaje y picardía, y tocar "Guardar y enviar al servidor".

## Bromas a contactos: primero se acepta la responsabilidad
Los contactos siempre suenan normal y nunca se trolean, salvo que el suscriptor elija a esa persona en la app
(sección "Bromas a mis contactos"), marque la casilla y toque **Acepto la responsabilidad**: por la broma y por el uso
de los datos de esa persona.
- La aceptación es **por persona** y se guarda en el servidor con fecha, versión y texto exacto (`bromas_contactos`). Sin Supabase vive en memoria: al reiniciar se pierde y la broma deja de hacerse.
- El candado está en el servidor (`app/bromas.py`), no solo en la app. Si no se puede comprobar la aceptación, no hay broma.
- Si un contacto sin broma aceptada llega a la Aduana (no contestaste), la IA lo atiende o toma el mensaje. Para saberlo, la app avisa `POST /contacto` con el número de esa llamada; se recuerda 2 minutos y no se guarda. La lista de contactos nunca se envía.
- La broma a un contacto no marca su número como spam ni va a Radio Chacota.
- El texto está en `app/bromas.py` y en `strings.xml`. Si cambia, hay que subir la versión en ambos y todos vuelven a aceptar.

## Seguridad: nunca perder una llamada
- Sin número de la Aduana o sin permiso de contactos, **todo suena normal**.
- Si el bot está caído, Asterisk manda la llamada directo a tu celular.
- La transferencia llega con el número de la Aduana, que la app siempre deja pasar (así no hay bucles).
- Ante la duda, la IA nunca trolea: manda la llamada al buzón.

## Estado de esta versión
**Probado:**
- Motor de puntaje, horario prohibido y feriados (14 pruebas).
- Función SQL de reputación, en PostgreSQL 16.
- Flujos de n8n, con la API de WhatsApp simulada.
- App: 9 pruebas y APK compilado.
- El pipeline de voz arma completo.

**Falta probar con datos reales:**
- Una llamada real por la troncal.
- Gemini Live con tu clave (verificar el nombre del modelo).
- El nivel del detector de silencio del marcador (`UMBRAL_RMS`).
- Los códigos de desvío en tu operador.

## Próximos pasos
- Notificación propia en la app con botones ✅/❌, más rápida que WhatsApp.
- Red compartida entre usuarios y reporte ❌ desde la app.
- Reclamo para INDECOPI generado desde la vista `evidencia_cobranza`.
- Panel con los troleos y el "contador de minutos robados".

## Post-llamada: transcripción, pito y revisión humana

Las llamadas troleadas (candidatas a Radio Chacota) pasan por un servicio aparte,
`postllamada`, que corre en el mismo VPS y no usa IA de pago:

1. Al colgar, el bot avisa a `http://127.0.0.1:8090/procesar`.
2. faster-whisper transcribe en CPU con tiempos por palabra (modelo `WHISPER_MODELO`, por defecto `small`).
3. `postllamada/pitar.py` tapa con pito: DNI, cuentas y teléfonos (también dictados), correos,
   nombres de quien llama y nombres de empresas. Es conservador: prefiere pitar de más.
4. El audio queda en `servidor/revision/pendientes/<id>/` y llega un WhatsApp con el texto tapado,
   un enlace firmado para escuchar y los botones **Publicar** / **Descartar**.
5. La decisión mueve la carpeta a `aprobados/` o `descartados/`. Nada se publica sin pasar por `aprobados/`.

Encender: completar `POSTLLAMADA_URL`, `WHISPER_MODELO` y `URL_PUBLICA_API` en `.env` y
`docker compose up -d --build postllamada`. Está limitado a 1 CPU y 2 GB de RAM para no
quitarle recursos a lo demás del VPS. Si se usa el Caddy de otro proyecto, agregar también
la ruta `/revision/*` hacia `127.0.0.1:8090`.

## Número compartido: ¿de quién es la llamada?

Varias personas desvían a un mismo número de la Aduana. El servidor sabe a quién iba cada llamada así:

1. **Cabecera de desvío.** Asterisk lee `Diversion` y `History-Info` con `PJSIP_HEADER` y se las pasa al bot. Si traen el celular de un suscriptor (`OWNER_PHONE` en el MVP), manda eso.
2. **Plan B.** Cuando la app rechaza una llamada, avisa a `POST /rechazo` ("rechacé el número X"); la hora la pone el servidor. Al entrar la llamada desviada se cruza número y hora (ventana de 20 s).
3. **Si no cuadra** (dos suscriptores con el mismo número a menos de 1 s, o el aviso no llega en 1,5 s), atiende el portero genérico, sin datos de nadie.

El resumen que va a n8n trae `suscriptor_metodo` (`cabecera`, `plan_b`, `plan_b_oculto`, `empate` o `sin_dato`) para medir en la prueba de la semana 2 qué camino funciona con cada operador.

## Etapa 1: portero, abuelitos grabados y tope de troleos

```
Llamada desviada → Asterisk contesta con un "¿aló?" grabado (Don Teófilo o Doña Chela)
  └─ escucha hasta 6 s cuánto tarda en hablar quien llama
       └─ pregunta a /portero (solo desde el VPS) → pasar | colgar | ia | grabado
            ├─ colgar:  nadie habla, o habla tarde (marcador predictivo)  ← el 98 %
            ├─ ia:      persona que habla enseguida → bot (recepción o troleo)
            ├─ grabado: spam conocido y ya se usaron los 15 troleos IA del mes
            └─ pasar:   emergencias y lista blanca → celular
```

- **Sin IA en el portero:** todo pasa en Asterisk con `BackgroundDetect` y audios del disco. Si el servidor no responde, la llamada va al bot y, si el bot tampoco está, al celular.
- **Tope:** 15 troleos con IA por usuario al mes (`app/portero.py`). Si el bot decide trolear y el tope ya se usó, pasa la llamada a `abuelitos-<tema>` y Asterisk reproduce una escena grabada armada al azar por `/escena` (corte a los 60 s). El contador vive en memoria por ahora; con varios servidores irá a Valkey.
- **Guion:** `servidor/guion/guion.csv` (58 frases). Se genera con `python -m herramientas.generar_voces` (Inworld TTS o grabaciones propias) y queda en `servidor/sonidos/`, montado en Asterisk como `aduana/<id>`. **No se graba hasta que Héctor apruebe el guion.**
- **Por calibrar con llamadas reales:** `MS_HABLO_TARDE` (4 s) en `app/portero.py`.

