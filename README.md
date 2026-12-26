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
- La API escucha solo en `127.0.0.1:8080`. Afuera se publica **solo por HTTPS (443)**: si el VPS ya tiene un proxy web, se le agrega el dominio `DOMINIO_API` apuntando a `127.0.0.1:8080`; si no, `docker compose --profile caddy up -d` levanta Caddy. Abre el 443/TCP (y el 80/TCP para que Caddy saque el certificado). **Nunca abras el 8080.** n8n la llama con el encabezado `X-Token: API_TOKEN` (clave maestra) y la app con `APP_TOKEN`, que solo sirve para `/plan`, `/ajustes`, `/rechazo`, `/contacto` y `/bromas/*`. **Nunca pongas `API_TOKEN` en un celular.** Al arrancar, el bot escribe en el registro líneas `SEGURIDAD:` con lo que falta arreglar en el `.env`.
- **Grabaciones:** se cifran con `GRABACIONES_CLAVE` antes de tocar el disco y van cifradas a Supabase; sin esa clave no se guarda ninguna. Se borran solas a los 30 días (365 la evidencia de cobranza en horario prohibido). Para escuchar una: `herramientas/abrir_grabacion.py`.

### Supabase
Cada negocio tiene **su propio proyecto** de Supabase; nunca se mezclan las bases. En el SQL Editor de cada uno, en este orden:

| Proyecto | Archivos de `supabase/` | Variables del `.env` |
|---|---|---|
| Aduana IA | `001_aduana`, `002_seguridad_evidencia`, `004_planes`, `005_bromas_contactos`, `006_aduana_cierre`, `010_aduana_seguridad`, `011_aduana_ventas` | `SUPABASE_URL`, `SUPABASE_SERVICE_KEY` |
| Secretaria VIP | `003_secretaria`, `007_secretaria_cierre`, `008_secretaria_seguridad`, `011_secretaria_activacion`, `012_secretaria_legal`, `014_secretaria_inscripcion`, `013_secretaria_bajas` | `SECRETARIA_SUPABASE_URL`, `SECRETARIA_SUPABASE_SERVICE_KEY` |

La 006 y la 007 cierran la base entera: la clave pública y los usuarios con sesión no pueden leer, escribir ni ejecutar nada, tampoco en las tablas que se creen después. Si alguna tabla queda abierta, la migración falla. Las que vengan luego se numeran desde 010, con RLS activo. Las `SERVICE_KEY` abren toda la base: van solo en el `.env` del servidor.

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

### Firmar la app
- `:app:assembleRelease` deja la APK sin firmar y `android/herramientas/firmar-aduana/armar_paquete.sh` arma el ZIP que Héctor abre en su PC (**FIRMAR**). La llave se crea y se queda ahí, en la carpeta `LlaveAduanaIA`: nunca va al repo, al chat ni al servidor, y no es la de Secretaria VIP.
- En cada versión, subir `versionCode` en `android/app/build.gradle.kts` y firmar con la **misma** llave.

### Términos y Política de Privacidad
- Los textos están en `servidor/herramientas/legal/`. `python3 -m herramientas.armar_legal` arma el HTML y el PDF de `servidor/legal/`; la app lleva esa misma copia. Con `--web CARPETA` sale la versión con el estilo de Radio Chacota.
- **Antes de publicar**, llenar titular, RUC, domicilio y correo en `datos.json`; mientras falten, las páginas dicen "Borrador".
- Públicas en `/terminos` y `/privacidad` (rutas en el `Caddyfile`; si el proxy es de otro proyecto, agregarlas ahí). Esas direcciones van en Google Play.
- La app pide aceptarlas al activar el filtro y al elegir plan, y las muestra siempre en la sección **Legal**. Si cambia un texto, subir la versión en `datos.json`, `VERSION_REGLAS` y `Legal.VERSION`: se pide aceptar de nuevo.

## Venta en la calle: demo del vendedor, código de activación y 7 días de prueba

```
Vendedor entra a /vendedor → muestra la demo → registra al cliente → el cliente yapea su mes + S/ 20
  └─ pago confirmado → se crea el código (ABCD-EFGH) → WhatsApp del cliente
       └─ app: «Activar con mi código» → 7 días de prueba + 30 días pagados
            ├─ se desafilia en los 7 días → se apaga y queda la devolución pendiente en /panel
            └─ se desafilia después → sigue hasta que vence y no se renueva
```

- **Dos demos:** la 1 (`/vendedor` → «Demo 1») le da al vendedor el guion paso a paso, con respuestas a cada duda, y lo que debe saber. La 2 la ve el cliente en el celular del vendedor («Demo 2») o por su cuenta en `/demo`, sin clave: un celular de ejemplo con la app instalada (`celular.js`) y las llamadas de los abuelitos (`llamada.js`). Copia los textos de la app: si cambian allá, cambiarlos también aquí, y no mostrar nada que la app todavía no haga. Cada demo muestra su video si están `servidor/descargas/aduana-demo-1.mp4` (vendedor) y `aduana-demo-2.mp4` (cliente); no van en git, se copian a la central al desplegar y se preparan con `ffmpeg -i video.mp4 -c copy -movflags +faststart aduana-demo-1.mp4` para que empiecen sin bajarse enteros.
- **Páginas:** `/vendedor` (código + clave de cada vendedor), `/demo` y `/panel` (Héctor, con `PLANES_TOKEN`: crear vendedores, confirmar pagos, ver códigos, marcar devoluciones). Los archivos están en `servidor/ventas_web/`.
- **Activación asistida** (`ACTIVACION_ASISTIDA` en `app/ventas.py`, S/ 20): se suma al primer mes de cualquier plan en un solo Yape y se paga una vez por persona. En los 7 días se devuelve el mes, no la activación asistida. Nunca se le llama «descarga» ni «inscripción».
- **Una troleada gratis por día** en los 7 días de prueba, además de las del plan (`regalar` en `app/planes.py`): se gasta antes que las del plan y no se acumula.
- **Comisión del vendedor** (`COMISION_NUEVO` y `COMISION_RENOVACION` en `app/ventas.py`): S/ 15 por cliente nuevo, que se gana cuando pasan los 7 días sin desafiliarse, y S/ 1 por cada renovación, siempre para quien trajo al cliente. El vendedor las ve en «Mis ventas»; Héctor las paga a mano el 15 y el 30 de cada mes (en febrero, el último día) y las marca en `/panel`. Si el cliente cancela antes de ese pago, la comisión pendiente se pierde.
- **El pago se confirma de dos formas:** a mano en `/panel` con el número de operación, o solo: el celular de cobro reenvía el aviso de Yape a `POST /ventas/yape/aviso` (`X-Token: YAPE_TOKEN`) y calza con el monto y los 3 números de seguridad que el vendedor escribió. Si hay duda, queda por confirmar a mano.
- **Nadie mueve plata aquí:** la devolución se paga a mano y se marca con su número de operación.
- **WhatsApp:** los mensajes salen como eventos a n8n (`aduana_codigo`, `aduana_renovada`, `aduana_devolucion`, `aduana_devuelto`, con `celular` y `texto`). Falta el flujo en n8n; mientras tanto el código se ve en `/panel`.
- **Encender:** llenar `PLANES_TOKEN`, `ADUANA_YAPE_NUMERO`, `ADUANA_YAPE_TITULAR` y `ADUANA_APP_URL` en el `.env`, correr `supabase/011_aduana_ventas.sql` y `supabase/016_aduana_activacion_asistida.sql` si se usa Supabase, y si el proxy web es de otro proyecto agregarle las rutas nuevas del `Caddyfile`.
- **Varios clientes a la vez:** cada llamada usa el celular, el personaje, las listas, el historial y el WhatsApp de su cliente (ver «Número compartido»).

## Bromas a contactos: primero se acepta la responsabilidad
Los contactos siempre suenan normal y nunca se trolean, salvo que el suscriptor elija a esa persona en la app
(sección "Bromas a mis contactos"), marque la casilla y toque **Acepto la responsabilidad**: por la broma y por el uso
de los datos de esa persona.
- La aceptación es **por persona** y se guarda en el servidor con fecha, versión y texto exacto (`bromas_contactos`). Sin Supabase vive en memoria: al reiniciar se pierde y la broma deja de hacerse.
- Elegir a quién trolear es del plan **Full**: con otro plan no se acepta la broma y, si el plan baja, ese contacto deja de trolearse.
- El candado está en el servidor (`app/bromas.py`), no solo en la app. Si no se puede comprobar la aceptación, no hay broma.
- Si un contacto sin broma aceptada llega a la Aduana (no contestaste), la IA lo atiende o toma el mensaje. Para saberlo, la app avisa `POST /contacto` con el número de esa llamada; se recuerda 2 minutos y no se guarda. La lista de contactos nunca se envía.
- La broma a un contacto no marca su número como spam ni va a Radio Chacota.
- El texto está en `app/bromas.py` y en `strings.xml`. Si cambia, hay que subir la versión en ambos y todos vuelven a aceptar.

## Seguridad: nunca perder una llamada
- Sin número de la Aduana o sin permiso de contactos, **todo suena normal**.
- Si el bot está caído, Asterisk manda la llamada directo al celular de ese cliente. Si se cae todo el servidor, solo puede hacerlo cuando el operador manda la cabecera de desvío y la central ya le había pasado antes una llamada a ese celular.
- Si no se sabe de qué cliente es una llamada, se cuelga: nunca se le pasa a otro.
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
4. El audio queda cifrado en `servidor/revision/pendientes/<id>/` y llega un WhatsApp con el texto tapado,
   un enlace firmado para escuchar (vence a los 7 días) y los botones **Publicar** / **Descartar**.
5. Lo aprobado pasa a `aprobados/` y lo descartado se borra en el acto. Nada se publica sin pasar por `aprobados/`.

Encender: completar `POSTLLAMADA_URL`, `WHISPER_MODELO` y `URL_PUBLICA_API` en `.env` y
`docker compose up -d --build postllamada`. Está limitado a 1 CPU y 2 GB de RAM para no
quitarle recursos a lo demás del VPS. Si se usa el Caddy de otro proyecto, agregar también
la ruta `/revision/*` hacia `127.0.0.1:8090`.

## Número compartido: ¿de quién es la llamada?

Varias personas desvían a un mismo número de la Aduana. El servidor averigua una vez a quién iba cada llamada y lo recuerda hasta que cuelga, con el id que le da Asterisk (`llamada`). Lo averigua así:

1. **Cabecera de desvío.** Asterisk lee `Diversion` y `History-Info` con `PJSIP_HEADER` y se las pasa al bot. Si traen el celular de un cliente activado (o `OWNER_PHONE` / `MOVIL_TITULAR`, la línea del titular), manda eso.
2. **Plan B.** Cuando la app rechaza una llamada, avisa a `POST /rechazo` ("rechacé el número X"); la hora la pone el servidor. Al entrar la llamada desviada se cruza número y hora (ventana de 20 s).
3. **Un solo cliente.** Mientras la central tenga un único cliente, la llamada sin cabecera ni aviso es suya.
4. **Si no cuadra** (el mismo número llamó a dos clientes en 20 s sin cabecera, desvió alguien que no es cliente, o el aviso no llega), se cuelga y queda una advertencia en el log. No se adivina.

Con el cliente ya identificado (`app/clientes.py`):

- **Celular:** el dialplan lo pide en `/cliente/movil?llamada=...` justo antes de marcar. Sale de la cuenta del cliente, nunca de la cabecera.
- **Personaje, listas y palabras:** cada app cambia solo los suyos con `/ajustes`. Se guardan en `aduana_ajustes` (`supabase/015_aduana_ajustes.sql`) o en `datos/ajustes.json`. Los del `.env` son solo de `OWNER_ID`.
- **WhatsApp:** cada aviso lleva `para` (el celular del cliente) y n8n no lo manda a ningún otro; el Sí/No de la Sala de Espera solo vale si lo toca ese celular.
- **Lo que sí se comparte a propósito:** los reportes de spam de un número sirven a todos.

**Al desplegar:** correr el SQL 015 si se usa Supabase, `python3 herramientas/armar_asterisk.py`, reiniciar Asterisk **y** el bot juntos, y volver a importar `n8n/aduana_whatsapp.json`.

El resumen que va a n8n trae `suscriptor_metodo` (`cabecera`, `plan_b`, `plan_b_oculto` o `unico`) para medir en la prueba de la semana 2 qué camino funciona con cada operador.

## Etapa 1: portero, abuelitos grabados y tope de troleos

```
Llamada desviada → Asterisk contesta con un "¿aló?" grabado (Don Teófilo o Doña Chela)
  └─ escucha hasta 6 s cuánto tarda en hablar quien llama
       └─ pregunta a /portero (solo desde el VPS) → pasar | colgar | ia | grabado
            ├─ colgar:  nadie habla, o habla tarde (marcador predictivo)  ← el 98 %
            ├─ ia:      persona que habla enseguida → bot (recepción o troleo)
            ├─ grabado: spam conocido y ya se usaron las troleadas en vivo del plan
            └─ pasar:   emergencias y lista blanca → celular
```

- **Sin IA en el portero:** todo pasa en Asterisk con `BackgroundDetect` y audios del disco. Si el servidor no responde, la llamada va al bot y, si el bot tampoco está, al celular.
- **Tope según el plan** (`app/planes.py`): Básico 10, Plus 30 y Full 60 troleadas en vivo al mes; luego siguen los abuelitos grabados (`abuelitos-<tema>`, escena al azar por `/escena`, corte a los 60 s). No hay plan gratis: todos pagan primero. Sin plan activo, al spam se le cuelga.
- **Elegir no es pagar:** la app elige con `POST /plan` y un plan pagado queda `pendiente`. Solo lo enciende `POST /plan/activar` con `X-Token-Planes: PLANES_TOKEN`, que no va en la app. El cobro aún no está programado; mientras tanto, la línea de prueba se enciende a mano desde la VPS:
  `curl -X POST 127.0.0.1:8080/plan/activar -H "X-Token-Planes: $PLANES_TOKEN" -H "Content-Type: application/json" -d '{"usuario_id":"<OWNER_ID>","plan":"full","monto":39.90,"vence":"<hoy + 30 días>T23:59:59-05:00","operacion":"linea-de-prueba-01"}'` (cada mes, con otra `operacion`)
- **Defensas contra tener un plan sin pagar:** el monto debe cubrir el precio; un pago enciende un solo plan de un solo cliente aunque llegue varias veces a la vez; ningún pago cubre más de 40 días; y `POST /plan/anular` (misma clave, `{"operacion":"..."}`) apaga el plan cuando el pago se devuelve. `/plan/activar` y `/plan/anular` no se publican por Caddy.
- **Dónde se guarda:** tablas de `supabase/004_planes.sql` y `supabase/010_aduana_seguridad.sql`, o `servidor/datos/planes.json` si no hay Supabase.
- **Guion:** `servidor/guion/guion.csv` (58 frases). Se genera con `python -m herramientas.generar_voces` (Inworld TTS o grabaciones propias) y queda en `servidor/sonidos/`, montado en Asterisk como `aduana/<id>`. **No se graba hasta que Héctor apruebe el guion.**
- **Por calibrar con llamadas reales:** `MS_HABLO_TARDE` (4 s) en `app/portero.py`.

