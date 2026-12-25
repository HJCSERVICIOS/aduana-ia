# Apps de iPhone (Aduana IA y Secretaria VIP)

Plan completo y lo que tiene que hacer Héctor: https://claude.ai/artifact/TeqziF8t6XUp6VQ84crAPL

## Qué hay aquí

| Carpeta | Qué es |
|---|---|
| `Aduana/` | App Aduana IA: guía para activar (silenciar desconocidos + desvío a la central), «Mis números» y ajustes. |
| `AduanaBloqueo/` | Extensión de Apple (Call Directory) que bloquea los números marcados y nombra a la central. |
| `Secretaria/` | App Secretaria VIP: entrar con WhatsApp, inicio, salir, borrar cuenta. |
| `Comun/` | Servidor (solo HTTPS), Llavero del iPhone y pantalla privada. |
| `Pruebas/` | Pruebas del filtro, mismos casos que Android. |
| `project.yml` | Descripción del proyecto. La Mac de GitHub genera el `.xcodeproj` con XcodeGen. |

## Cómo se arma sin Mac

- `.github/workflows/ios.yml`: en cada cambio, una Mac de GitHub corre las pruebas, arma las dos apps
  y deja capturas en un iPhone simulado (Actions → iPhone → artefacto `capturas-iphone`). Gratis y sin cuenta de Apple.
- `.github/workflows/ios-testflight.yml`: firma y sube a TestFlight. Se corre a mano cuando existan la cuenta
  Apple Developer y los 4 secretos (APPLE_EQUIPO, ASC_ISSUER_ID, ASC_KEY_ID, ASC_KEY_P8).

## Diferencias con Android

- La casilla legal (sin marcar) está en «Activar»: sin aceptarla no se ven los pasos. Los textos salen de `servidor/legal`.
- Apple no deja que una app rechace ni conteste llamadas. Aduana usa «Silenciar desconocidos» + desvío
  `**67*` / `**61*` a la central; los números marcados los bloquea el propio iPhone y caen en el mismo desvío.
- Los códigos con `*` y `#` no se pueden marcar desde una app: la app los copia y el cliente los pega en Teléfono.
- Las capturas de pantalla no se pueden bloquear: la pantalla se tapa al salir de la app y se avisa si hay captura.
- Sin precios, Yape ni botón de pagar dentro de la app de iPhone (norma 3.1.3(f)).
- Falta en el servidor: `POST /app/borrar-cuenta` (Apple exige borrar la cuenta desde la app) y una cuenta
  de prueba con código fijo para el revisor de Apple.
