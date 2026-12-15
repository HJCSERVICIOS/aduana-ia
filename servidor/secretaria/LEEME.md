# Secretaria VIP — esqueleto

Secretaria virtual con IA para abogados, médicos, contadores y empresarios.
Contesta, agenda citas, toma mensajes, pasa llamadas urgentes y **da recados por
contacto** ("cuando llame la señora Carmen, dile que su sentencia sale el martes").

Es otra marca, pero vive en el mismo repo y el mismo servidor que Aduana IA:
usa la misma central (Asterisk), el mismo portero de 0–6 s, el mismo motor de voz
(pipecat + Gemini), Supabase y n8n/WhatsApp.

## Cómo entra una llamada

```
Llaman al profesional → no contesta / ocupado → desvío al número de la central
 └─ Asterisk: "¿aló?" grabado + portero 0-6 s (sin IA, costo 0)
     ├─ robot / marcador → se cuelga (NO gasta minutos del plan)
     ├─ emergencia / lista blanca → pasa al celular
     ├─ spam conocido → troleo si también tiene Aduana; si no, se cuelga
     └─ persona real → servidor: ¿este número es de un cliente con Secretaria?
          ├─ sí y le quedan minutos → extensión "secretaria" (IA)
          │     · recado pendiente para este número → lo entrega
          │     · dudas → responde con la ficha (horario, dirección, precios)
          │     · cita → horas libres → reserva
          │     · urgente → pasa al celular del profesional
          │     · si no → toma mensaje
          ├─ sí pero sin minutos → buzón grabado (sin IA)
          └─ no → recepción normal de Aduana
     Al colgar: resumen por WhatsApp (n8n) y se descuentan los minutos.
```

## Archivos

| Archivo | Qué hace |
|---|---|
| `modelos.py` | Ficha del cliente, planes (minutos), recado, cita |
| `libreta.py` | Guarda fichas, recados, citas y minutos (memoria o Supabase) + regla de privacidad |
| `agenda.py` | Horas libres según horario y citas; reserva; "martes 15 a las 3:30 de la tarde" |
| `minutos.py` | Tope por plan, aviso al 80 %, llamadas < 15 s gratis |
| `ruteo.py` | **El cruce con Aduana**: ajusta la decisión del portero |
| `whatsapp.py` | Órdenes por WhatsApp sin IA: `recado Carmen 987654321: ...`, `aviso: ...`, `recados`, `minutos` |
| `prompts.py` | Cómo habla la secretaria y sus reglas fijas |
| `llamada.py` | La llamada de voz (pipecat + Gemini Live) con sus herramientas |
| `api.py` | Rutas `/secretaria/*` (en la misma API de Aduana) |
| `fichas_ejemplo.json` | Un cliente de prueba |
| `../../supabase/003_secretaria.sql` | Tablas (solo el servidor las lee) |

## Privacidad de los recados

Un recado se entrega **solo** si quien llama lo hace desde el número que dejó el
profesional, o si dice su nombre y la clave de control. Si no, la secretaria no
revela nada y toma el mensaje.

## Encender (cuando Héctor dé el OK)

1. `SECRETARIA_RANURAS=1` en el `.env` (0 = apagada).
2. Correr `supabase/003_secretaria.sql` (o usar `fichas_ejemplo.json` sin Supabase).
3. Grabar `sonidos/buzon-secretaria` ("El profesional no puede atender; deje su mensaje después del tono").
4. Crear la carpeta `servidor/buzon` con permiso para el usuario de Asterisk.
5. En n8n: reenviar los WhatsApp del profesional a `POST /secretaria/whatsapp` y los eventos
   `secretaria_resumen`, `secretaria_cita`, `secretaria_urgente`, `secretaria_minutos` a su WhatsApp.

## Falta (siguientes PRs)

- Google Calendar del profesional (hoy las citas se guardan en Supabase).
- Alta en 5 minutos: armar la ficha sola desde su web o perfil de Google Maps.
- Transcribir los mensajes del buzón (reusar la post-llamada con faster-whisper).
- Resumen diario por WhatsApp y panel/app para el profesional.
- Un número propio por cliente VIP (opcional) si el desvío compartido no basta.
