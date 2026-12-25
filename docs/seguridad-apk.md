# Seguridad de la APK de Secretaria VIP (fuera de Play Store)

Decisión de Héctor (16-dic-2026): la app del cliente se reparte como APK por WhatsApp, sin Play Store
por ahora. Este documento dice cómo se hace sin que nadie pueda colar una app falsa ni leer datos
de pacientes. Versión en lenguaje simple: el Claude Doc «Plan de seguridad de la APK».

## 1. Amenazas que cuidamos

| Riesgo | Cómo se evita |
|---|---|
| Alguien reenvía por WhatsApp una APK alterada (con virus) | Por WhatsApp va el **enlace** `https://…/app/descargar`, nunca el archivo. La página lo advierte. Android rechaza instalar encima de nuestra app algo con otra firma. |
| Nos roban la llave de firma y sacan una «actualización» falsa | La llave se crea y vive en la PC de Héctor (fuera del repo, de la VPS y del chat), con 2 copias cifradas y claves en un gestor. `publicar_apk.sh` se niega a publicar si la firma no es la nuestra. |
| Un servidor o red falsa (wifi pública) entrega otra APK | Solo HTTPS (Caddy + Let's Encrypt, HSTS). La app solo confía en certificados del sistema y verifica sha256 **y** firma antes de instalar. |
| Alguien entra a la cuenta de un médico | Sin contraseñas: celular + código de 6 cifras por WhatsApp (5 min, 5 intentos, 3 códigos/15 min por número, 10 por IP). La respuesta no revela si el número es cliente. |
| Roban el celular o copian los archivos de la app | La llave de sesión se guarda cifrada con AES-256 del Android Keystore. Sin backups (`allowBackup=false`, reglas de extracción). `FLAG_SECURE`: sin capturas ni vista previa. «Salir de todo» cierra todas las sesiones. |
| Roban la base de datos del servidor | Solo guardamos la huella (sha256) de cada llave de sesión y la huella HMAC de cada código. |
| Nos regresan a una versión vieja con fallas | La app solo acepta `version_codigo` mayor que el instalado. |

## 2. Llave de firma (una sola vez)

**Camino fácil (Windows, sin instalar nada):** `bash android/herramientas/firmar/armar_paquete.sh <apk sin firmar> <salida.zip>` arma
un ZIP que Héctor descomprime en su PC. Doble clic en `FIRMAR.bat`: la primera vez crea la llave en
`C:\Users\<él>\LlaveSecretariaVIP`, y siempre deja en `LISTO` la APK firmada y su `version.json`. A mano:

1. En la PC de Héctor: `bash android/herramientas/crear_llave.sh ~/llaves/secretaria-vip.jks` (RSA 4096, PKCS12, 27 años).
2. Copias: una en USB guardado bajo llave y otra en la nube **cifrada**. Claves en Bitwarden (gratis).
3. `android/keystore.properties` (en .gitignore) apunta al archivo. Firmado v2 + v3 (v3 permite rotar la llave en el futuro sin perder clientes).
4. La huella SHA-256 se publica en la página de descarga y en `version.json`.

Nunca: subir el .jks a GitHub, a la VPS o a un chat; firmar en GitHub Actions con la llave como secreto.

## 3. Publicar una versión

1. Subir `versionCode` en `android/secretaria/build.gradle.kts`.
2. Android Studio → Build → Generate Signed APK (o `./gradlew :secretaria:assembleRelease`).
3. `SECRETARIA_HUELLA=<huella> bash android/herramientas/publicar_apk.sh <apk> "Notas" [true si es obligatoria]`.
4. Copiar `servidor/descargas/` a la VPS (scp). El contenedor la monta en `/srv/descargas` (solo lectura).

## 4. Descarga e instalación del cliente

- Enlace único: `https://secretaria.paenchanchar.com/app/descargar` (luego, dominio propio de la marca).
- La página explica en 5 pasos «Permitir de esta fuente» y el aviso de Play Protect.
- Primera vez: lo acompaña el visitador médico. Xiaomi/Redmi a veces pide desactivar «análisis de apps»: no se pide eso; si bloquea, se escala a soporte.

## 5. Actualizaciones

`/app/version` → si hay versión mayor: descarga → compara sha256 → compara firma con la instalada →
`PackageInstaller` (Android pide confirmar al usuario). La primera vez pide permiso de «instalar apps
desconocidas» para nuestra app. `obligatoria: true` no deja seguir sin actualizar (para fallas de seguridad).

## 6. Entrada del cliente

`POST /app/codigo {celular}` → n8n manda el código con la plantilla de **autenticación** de Meta
(evento `app_codigo`). `POST /app/entrar {celular, codigo, equipo}` → llave de 30 días.
Rutas con sesión: `Authorization: Bearer <llave>`. El celular debe ser el `movil` de la ficha.

Las sesiones se guardan en Supabase (solo su huella), la app muestra los celulares conectados y cada entrada
avisa por WhatsApp. Ver [seguridad-secretaria.md](seguridad-secretaria.md).

La primera vez entra con su **código de activación**: `POST /app/activar {celular, codigo, equipo}`. Llega al WhatsApp del
cliente cuando se confirma su pago, tiene 8 caracteres, sirve una vez y solo con ese celular. Máximo 5 intentos cada 15
minutos. `POST /app/desafiliar` usa el cliente de la sesión, nunca uno que venga en el cuerpo.

## 7. Datos y Ley 29733 (datos de salud = sensibles)

- Viajan cifrados (TLS) y en el celular quedan cifrados; mínimos en el teléfono (se piden al servidor).
- Falta (antes de vender): política de privacidad en la página de descarga y en la app; contrato de
  encargo con cada profesional (él es el titular de los datos de sus pacientes, nosotros encargados);
  registro del banco de datos ante la ANPD; aviso de flujo transfronterizo (Google/Gemini, Supabase);
  procedimiento de incidentes (aviso a la ANPD en 48 h). Revisarlo con un abogado.

## 8. Google: verificación de desarrolladores

Desde el 30-set-2026 Android exige que las apps instaladas fuera de Play vengan de un desarrollador
verificado en Indonesia, Singapur y Tailandia; Google anunció que se extiende a todo el mundo en 2027.
Perú aún no. Cuando llegue: cuenta de Android Developer Console (US$25, DNI) y registrar el paquete
`pe.secretariavip.app` con la huella de nuestra llave. Por eso la llave debe ser una sola y estar bien guardada.
Fuente: https://support.google.com/android-developer-console/answer/16561738

## 9. Qué falta para la APK completa

Hecho en este esqueleto: módulo `android/secretaria` (entrar con código, cofre cifrado, actualizador
con verificación de firma, sin backups, sin capturas), rutas `/app/*` con pruebas, página de descarga,
scripts de llave y publicación, Caddy y docker-compose.

Falta:
1. Pantallas: resumen del día y minutos, recados, agenda, «Darle órdenes» (micrófono), configurar
   (llamar a la central), **activar el desvío de llamadas** (códigos por operador), pagar con Yape, recomendar.
   Propuesta: cáscara nativa (lo de seguridad) + pantallas servidas por nuestro servidor, para cambiarlas sin reinstalar.
2. Rutas `/app/*` con sesión para esas pantallas (reutilizan lo que ya usa el simulador).
3. Compilar y probar en 3 celulares (Samsung, Xiaomi, Motorola). Compila desde el 25-dic; falta probarlo en un teléfono.
4. Plantilla de autenticación en Meta para el código.
5. Lo legal del punto 7.
