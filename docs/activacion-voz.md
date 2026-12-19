# Activación por voz: «Secretaria» (el nombre es opcional)

**Héctor 19-dic 13:49: la palabra clave es «secretaria» (o «secretario»); el nombre es secundario.** Para no
despertarse con «la secretaria del colegio llamó», la palabra tiene que ir **al inicio de lo que se dice después
de una pausa** (se permite «oye», «a ver», «hola» antes). «Mi/su/la secretaria…» no la despierta.

Decidido por Héctor el 19-dic-2026: **Vosk** para la activación (principal) y **Whisper** para la orden y de
respaldo. Todo dentro del celular. Sirve para cualquier nombre sin entrenar nada.

> Primero se integró solo Whisper (plan B). Después la prueba de 812 audios
> (`investigacion/prueba-secretaria-laura/`) mostró que Vosk con lista cerrada acierta 97 % en silencio y casi no
> se confunde (0,8 %), gastando menos batería. Héctor eligió Vosk como principal.

## Cómo funciona

1. El cliente enciende la escucha en la app. Queda el aviso fijo **«Secretaria escuchando»** (Android 14 lo exige
   para usar el micrófono, y solo deja encenderlo con la app abierta; tras reiniciar el celular hay que abrir la app).
2. **Vosk** (`Oreja.kt`, modelo pequeño español 0.42) escucha con una lista cerrada: «secretaria», «secretario»,
   su nombre y ~200 palabras parecidas y comunes para descartar trampas + confianza ≥ 0,9. Se despierta si la
   frase EMPIEZA con «secretaria».
3. **sherpa-onnx (Silero VAD)** corta las frases; **Whisper** solo trabaja cuando Vosk la despertó:
   - Si la orden viene en la misma frase («Secretaria Laura, recuérdame…»), Whisper pasa esa frase a texto y se
     manda lo que va después del nombre.
   - Si solo la llama, suena un tono y la siguiente frase (hasta 8 s) es la orden.
4. Si después de «secretaria» dice su nombre, se salta; el nombre se compara por sonido (Whisper oye «Secretaria
   en la hora» por «Secretaria Laura» o «Yeceña» por «Yesenia»).
5. **Respaldo**: si Vosk no carga, Whisper transcribe cada frase y `Despertador.kt` aplica la misma regla.

Riesgo que queda: una frase que EMPIECE con «Secretaria…» hablando de otra cosa («Secretaria del colegio llamó»)
sí la despierta. No es grave: ella lee lo que entendió y no hace nada sin orden clara. La prueba de 812 audios
se hizo con «secretaria laura»; con la palabra sola hay que medir las falsas alarmas otra vez.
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
bash servidor/herramientas/bajar_modelos_voz.sh        # Vosk ~40 MB + Whisper tiny ~104 MB
bash servidor/herramientas/bajar_modelos_voz.sh base   # Vosk + Whisper base ~161 MB: entiende mejor la orden
```

Deja los archivos y `modelos.json` (con sha256) en `servidor/descargas/modelos/`. La app los baja la primera vez
de `/app/modelos/...`, revisa el sha256 y avisa si está con datos móviles.

Vosk se baja de alphacephei.com. Su sha256 se imprime la primera vez; para fijarlo: `SHA_VOSK=<sha> bash …`.
La app descomprime el zip en su carpeta privada (revisa que no haya rutas raras).

Vosk para Android viene de Maven Central (`com.alphacephei:vosk-android:0.3.75`). El `.aar` de sherpa-onnx (50 MB) tampoco va en el repo: `android/secretaria/build.gradle.kts` lo baja de GitHub
y revisa su sha256 al compilar.

## Prueba de Whisper (19-dic, en PC, voces sintéticas peruanas)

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

- Grabar 20 a 30 audios reales (Héctor, gente mayor, celular en el bolsillo) diciendo la frase.

Licencias: Vosk y su modelo Apache-2.0, sherpa-onnx Apache-2.0, Silero VAD MIT, Whisper MIT.
