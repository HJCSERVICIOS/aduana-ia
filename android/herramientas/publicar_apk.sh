#!/usr/bin/env bash
# Revisa una APK ya firmada y arma lo que se sube a la VPS (servidor/descargas/):
#   secretaria-vip.apk + version.json (versión, sha256 del archivo y huella de nuestra firma).
# La app instalada solo acepta la actualización si las tres cosas coinciden.
#
# Uso:  bash publicar_apk.sh  secretaria/build/outputs/apk/release/secretaria-release.apk  "Notas para el cliente" [obligatoria]
# Necesita apksigner y aapt2 del Android SDK (build-tools) en el PATH.
set -euo pipefail
apk="${1:?Ruta de la APK firmada}"
notas="${2:-Mejoras y correcciones.}"
obligatoria="${3:-false}"
salida="$(cd "$(dirname "$0")/.." && pwd)/../servidor/descargas"
huella_esperada="${SECRETARIA_HUELLA:?Ponga en SECRETARIA_HUELLA la huella SHA-256 de NUESTRA firma (la que dio crear_llave.sh)}"

certs="$(apksigner verify --verbose --print-certs "$apk")"
# Con minSdk 29 apksigner solo revisa la v3 y muestra la v2 como «false».
echo "$certs" | grep -Eq "Verified using v[23] scheme .*: true" \
  || { echo "La APK no tiene firma v2 o v3 válida"; exit 1; }
firma="$(echo "$certs" | sed -n 's/.*certificate SHA-256 digest: //p' | head -1 | tr -d ': ' | tr 'A-F' 'a-f')"
esperada="$(echo "$huella_esperada" | tr -d ': ' | tr 'A-F' 'a-f')"
[ "$firma" = "$esperada" ] || { echo "La APK NO está firmada con nuestra llave. No se publica."; exit 1; }

datos="$(aapt2 dump badging "$apk" | head -1)"
paquete="$(echo "$datos" | sed -n "s/.*name='\([^']*\)'.*/\1/p")"
codigo="$(echo "$datos" | sed -n "s/.*versionCode='\([^']*\)'.*/\1/p")"
nombre="$(echo "$datos" | sed -n "s/.*versionName='\([^']*\)'.*/\1/p")"
[ "$paquete" = "pe.secretariavip.app" ] || { echo "Paquete inesperado: $paquete"; exit 1; }

mkdir -p "$salida"
cp "$apk" "$salida/secretaria-vip.apk"
sha="$(sha256sum "$salida/secretaria-vip.apk" | cut -d' ' -f1)"
python3 - "$salida/version.json" "$codigo" "$nombre" "$sha" "$firma" "$notas" "$obligatoria" <<'PY'
import json, sys
ruta, codigo, nombre, sha, firma, notas, obligatoria = sys.argv[1:]
json.dump({"version_codigo": int(codigo), "version_nombre": nombre, "sha256": sha,
           "firma_sha256": firma, "notas": notas, "obligatoria": obligatoria == "true"},
          open(ruta, "w"), ensure_ascii=False, indent=2)
PY
echo "Listo: versión $nombre ($codigo), sha256 $sha"
echo "Subir $salida/ a la VPS (servidor/descargas/) con scp. El enlace para WhatsApp es:"
echo "  https://secretaria.paenchanchar.com/app/descargar"
