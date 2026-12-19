# Activación por voz: «Secretaria + nombre»

Decidido por Héctor el 19-dic-2026 (plan B): **sherpa-onnx + Whisper**, todo dentro del celular.
Sirve para cualquier nombre sin entrenar nada.

## Cómo funciona

1. El cliente enciende la escucha en la app. Queda el aviso fijo **«Secretaria escuchando»** (Android 14 lo exige
   para usar el micrófono, y solo deja encenderlo con la app abierta; tras reiniciar el celular hay que abrir la app).
2. **sherpa-onnx (Silero VAD)** escucha siempre, pero solo despierta a Whisper cuando alguien habla.
3. **Whisper** (tiny por defecto) pasa esa frase a texto en español, sin internet.
4. `Despertador.kt` busca «secretaria/secretario + nombre» comparando por sonido (Whisper oye «Secretaria en la
   hora» por «Secretaria Laura» o «Yeceña» por «Yesenia»).
   - Si la orden viene en la misma frase («Secretaria Laura, recuérdame…»), se manda de una vez.
   - Si solo la llama, suena un tono y la siguiente frase (hasta 8 s) es la orden.
5. Al servidor (`POST /app/orden`) va **solo el texto** de la orden, nunca el audio. El servidor la entiende igual
   que una orden por WhatsApp y ella contesta con la voz del celular y una notificación.

## Nombre de la secretaria

- En la configuración por voz, después de «¿voz masculina o femenina?», se pregunta:
  «¿Qué nombre le quiere poner a su secretaria? Por ejemplo: Laura, Carmen o Sofía.» (`Ficha.nombre_asistente`).
- También se cambia desde la app («Cambiar el nombre de mi secretaria»).
- Supabase: `nombre_asistente` (agregado en `003_secretaria.sql`, con `add column if not exists`).

## Modelos (no van dentro de la APK)

En la VPS, una vez:

```bash
bash servidor/herramientas/bajar_modelos_voz.sh        # Whisper tiny, ~104 MB
bash servidor/herramientas/bajar_modelos_voz.sh base   # Whisper base, ~161 MB: oye mejor los nombres
```

Deja los archivos y `modelos.json` (con sha256) en `servidor/descargas/modelos/`. La app los baja la primera vez
de `/app/modelos/...`, revisa el sha256 y avisa si está con datos móviles.

El `.aar` de sherpa-onnx (50 MB) tampoco va en el repo: `android/secretaria/build.gradle.kts` lo baja de GitHub
y revisa su sha256 al compilar.

## Prueba hecha (19-dic, en PC, voces sintéticas peruanas)

| Frase | Whisper tiny | Whisper base |
|---|---|---|
| Secretaria Laura, recuérdame llamar a Pedro… | «secretaria en la hora, recuerda me llamar…» ✔ (por sonido) | «Secretaria Laura, recuerda me llamara…» ✔ |
| La secretaria del colegio llamó a Laura | no despierta ✔ | no despierta ✔ |
| Secretaria Carmen (si se llama Laura) | no despierta ✔ | no despierta ✔ |
| Secretaria Yesenia, anota una cita… | «Secretaría de Yesena» ✔ | «Secretaria Yeceña» ✔ |

Tiempo por frase en PC: tiny 0,1–0,4 s, base 0,2–0,8 s. En un celular barato puede ser 3 a 5 veces más.

## Falta probar en un celular real

- Batería en un día normal de consultorio (con ruido de fondo Whisper trabaja más).
- Xiaomi/Huawei/Oppo: permitir «inicio automático» y quitar el ahorro de batería a la app.
- Aviso de cada hora («¿le leo su agenda?»): va después, dentro de este mismo servicio.

Licencias: sherpa-onnx Apache-2.0, Silero VAD MIT, Whisper MIT.
