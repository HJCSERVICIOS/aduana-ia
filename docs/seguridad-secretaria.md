# Seguridad de Secretaria VIP

Qué protege a los clientes, dónde está en el código y qué falta para encender (25-dic-2026).
La seguridad de la app de Android en sí está en [seguridad-apk.md](seguridad-apk.md).

## Qué hay

| Riesgo | Protección | Dónde |
|---|---|---|
| Roban la base o una copia de respaldo | Recados, citas, llamadas, pendientes, contactos, DNI y clave del jefe se guardan cifrados. La clave está solo en el `.env`. | `secretaria/cifrado.py` |
| Copian los mensajes de voz del disco | Se cifran a los pocos minutos y se borran a los 30 días. | `secretaria/retencion.py` |
| Guardar datos de más | Borrado diario: recados entregados o vencidos 30 días; llamadas, citas y pendientes hechos 180; cruces de Yape 90. | `secretaria/retencion.py`, `008` |
| El cliente quiere irse | «Borrar mi cuenta» en la app. Quedan sus pagos sin nombre y la huella de su DNI. Si está en sus 7 días, primero se anota su devolución y su celular queda solo hasta que se le yapea. | `secretaria/cuenta.py`, `013` |
| Datos de quien ya no es cliente | A los 30 días sin servicio (plan vencido, desafiliado o que nunca pagó) se borra todo, con aviso por WhatsApp 7 días antes. No se borra a quien se le debe dinero. | `secretaria/cuenta.py`, `013` |
| Usar las alertas de emergencia para molestar | Máximo 6 timbrazos de emergencia por hora a cada cliente; el WhatsApp llega siempre. | `secretaria/marcador.py` |
| Pierde el celular | «Cerrar en todos» en la app o «cerrar sesiones» por WhatsApp; también cambia el enlace del calendario. Aviso por WhatsApp en cada entrada. | `secretaria/cuenta.py` |
| Adivinar el código de entrada | 5 intentos por código, 3 códigos cada 15 min y 10 por día por celular, y topes por IP. | `secretaria/acceso_app.py` |
| Llaman falsificando el número del jefe | Sin clave no se le lee nada. Con clave: 3 fallos por llamada, 6 por hora y aviso al dueño. | `secretaria/llamada.py`, `bloqueos.py` |
| Alguien prueba nombres para oír recados ajenos | Máximo 3 nombres por llamada; solo puede dar por entregado lo que se le leyó. | `secretaria/llamada.py` |
| Activar un plan sin pagar | Si el aviso de Yape trae código, la captura debe mostrar el mismo. Máximo 6 capturas al día por celular. | `secretaria/yape.py`, `api.py` |
| Rutas internas a la vista | Caddy publica solo las rutas que lo necesitan; `/docs` apagado; tope de 12 MB. | `Caddyfile`, `app/blindaje.py` |
| Datos en los registros | No se escriben direcciones, códigos, recados ni respuestas de la IA. | `app/avisos.py`, `libreta.py` |
| Encender a medio proteger | Con la base conectada, no arranca si falta una clave, es corta o quedó la de ensayo. | `secretaria/arranque.py` |

## Antes de encender

1. En el `.env` de la VPS: `API_TOKEN`, `APP_PIMIENTA`, `YAPE_TOKEN`, `N8N_CLAVE` (cada una distinta, `openssl rand -hex 32`)
   y `SECRETARIA_CLAVE_DATOS`. **Guardar copia de `SECRETARIA_CLAVE_DATOS` en el gestor de claves: si se pierde, lo cifrado no se recupera.**
2. Borrar `CLAVE_PRUEBA`, volver a correr `herramientas/armar_asterisk.py` y cerrar los puertos de ensayo en los dos firewalls.
3. SQL en el proyecto de Supabase de Secretaria, en orden: `003`, `007`, `008`, `011`, `012`, `014`, `013`.
4. La VPS usa el Caddy de Chatwoot, no nuestro `Caddyfile`: crear el DNS `secretaria.paenchanchar.com` y copiarle los dos bloques, uno por dominio (con su
   `respond 404` final), y poner la IP de ese Caddy en `PROXY_CONFIABLE`. Si se publica el dominio entero, quedan a la vista las rutas internas.
   - Dominios (Héctor, 25-dic): Aduana usa `aduana.paenchanchar.com` y Secretaria VIP `secretaria.paenchanchar.com`. Registro DNS por crear:
     tipo `A`, nombre `secretaria`, valor `187.53.111.206` (el mismo VPS de `aduana`), sin AAAA ni proxy.
   - Hoy `aduana.paenchanchar.com` muestra el simulador de Secretaria VIP. Al encender, `/simulador` y `/vender` pasan a
     `secretaria.paenchanchar.com`, con `SECRETARIA_URL_PUBLICA=https://secretaria.paenchanchar.com`, y el dominio de Aduana queda solo con lo suyo.
5. n8n: en el Webhook, Authentication → Header Auth con la cabecera `X-Aduana-Clave`. Enviar por WhatsApp los eventos
   `app_codigo`, `app_entrada`, `app_cuenta_borrada`, `secretaria_por_borrar` y `secretaria_clave_bloqueada`. El `cliente_id` sale del número
   verificado del WhatsApp, nunca del texto.

## Cambiar la clave de cifrado

`SECRETARIA_CLAVE_DATOS=<nueva>,<anterior>`: se cifra con la primera y se lee con cualquiera. No quitar la anterior: lo guardado
antes la necesita, y la huella del DNI sale de la última de la lista.

## Pruebas

`python -m pytest -q` en `servidor/`. Para probar contra una base real: Postgres con `003`, `007`, `008`, `011`, `012`, `014` y `013`, PostgREST encima y
`POSTGREST_URL` y `POSTGREST_JWT` (rol `service_role`) en el entorno.
