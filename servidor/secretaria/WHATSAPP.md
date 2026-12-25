# WhatsApp real, buzón y llamadas salientes de la Secretaria VIP (25-dic)

## Claves en el `.env` de la VPS (nunca por chat)
| Variable | Qué es |
|---|---|
| `SECRETARIA_WA_TOKEN` | token permanente de la app de Meta (usuario del sistema) |
| `SECRETARIA_WA_PHONE_ID` | «Phone number ID» del número de WhatsApp de la Secretaria |
| `META_APP_SECRET` | «Clave secreta de la app» (verifica que el mensaje viene de Meta) |
| `SECRETARIA_ADMIN_WHATSAPP` | WhatsApp de la empresa (revisiones de Yape, comisiones) |
| `SECRETARIA_WA_IDIOMA` | idioma de las plantillas (`es` o `es_PE`) |
| `SECRETARIA_MARCAR_PRUEBA=robot` | solo pruebas: la central llama al robot, nunca a un celular |

## Plantillas para aprobar en Meta (categoría «Utilidad», idioma Español)
Una sola variable `{{1}}`, en medio del texto (Meta no deja una variable al inicio ni al final).

| Nombre | Texto propuesto | Cuándo sale |
|---|---|---|
| `secretaria_bienvenida` | ¡Hola! Soy su Secretaria VIP. {{1}} Cualquier duda, escríbame por aquí. | alta de un cliente |
| `secretaria_resumen` | Este es el resumen de su día: {{1}} Si necesita algo más, escríbame. | resumen de la noche fuera de las 24 h |
| `secretaria_cobro` | Aviso de pago de su Secretaria VIP: {{1}} Gracias por su confianza. | cobro y fin de la prueba |
| `secretaria_aviso` | Su secretaria le informa: {{1}} Responda a este mensaje para darme órdenes. | todo lo demás fuera de las 24 h |
| `secretaria_recado` | Le escribimos de parte de su profesional: {{1}} Este número no recibe respuestas. | a quien llamó |

## n8n
Importar `n8n/secretaria_whatsapp.json`, poner la clave de verificación y el `API_TOKEN` en sus dos nodos de
código y encenderlo. En Meta → Webhooks: URL `https://<n8n>/webhook/secretaria-whatsapp`, la misma clave de
verificación, suscribir «messages». Lo que sale (avisos) va directo del servidor a Meta; n8n solo recibe.

## Buzón y central
- Al colgar en el buzón, Asterisk llama a `/secretaria/buzon/listo`; se transcribe con Gemini y se anota.
- Saludo del buzón: uno por cliente, con su nombre y la voz Piper de su secretaria (`anuncios/buzon/`).
- La central marca dejando un «call file» en `servidor/salientes` (= `/var/spool/asterisk/outgoing`).
  Asterisk corre como usuario `asterisk`: la carpeta debe ser escribible por él (`chmod 777 servidor/salientes`).
  Sin `TRONCAL_USUARIO` no marca nada.
