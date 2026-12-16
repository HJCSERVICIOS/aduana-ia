#!/usr/bin/env bash
# Crea la LLAVE DE FIRMA de Secretaria VIP. Se hace UNA SOLA VEZ en la vida de la app.
# Si se pierde, los clientes no podrán actualizar: habría que desinstalar e instalar de nuevo.
# Si se la roban, alguien podría hacer una "actualización" falsa.
#
# Reglas (docs/seguridad-apk.md):
#  - Correr en la PC de Héctor, NUNCA en la VPS, en el celular ni en el chat.
#  - Guardar el .jks FUERA de la carpeta del repo, y 2 copias: USB guardado + nube cifrada.
#  - Las dos claves en un gestor de contraseñas (Bitwarden), nunca en WhatsApp ni en un .txt.
#
# Uso:  bash crear_llave.sh  /ruta/fuera/del/repo/secretaria-vip.jks
set -euo pipefail
destino="${1:?Diga dónde guardar la llave, fuera del repo: bash crear_llave.sh ~/llaves/secretaria-vip.jks}"
repo="$(cd "$(dirname "$0")/../.." && pwd)"
mkdir -p "$(dirname "$destino")"
case "$(cd "$(dirname "$destino")" && pwd)/" in
  "$repo"/*) echo "No: la llave no puede quedar dentro del repo ($repo)."; exit 1 ;;
esac
[ -e "$destino" ] && { echo "Ya existe $destino. No se sobrescribe una llave."; exit 1; }

# keytool pide las claves por teclado (no quedan en el historial).
keytool -genkeypair -v -keystore "$destino" -storetype PKCS12 \
  -alias secretaria-vip -keyalg RSA -keysize 4096 -validity 10000 \
  -dname "CN=Secretaria VIP, O=Secretaria VIP, C=PE"

echo
echo "Listo. Huella de la firma (se publica en la página de descarga):"
keytool -list -v -keystore "$destino" -alias secretaria-vip | grep -i "SHA256:"
echo
echo "Ahora: crear android/keystore.properties (no se sube a git) con:"
echo "  archivo=$destino"
echo "  alias=secretaria-vip"
echo "  clave_almacen=...   clave_llave=..."
