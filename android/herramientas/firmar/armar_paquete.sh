#!/usr/bin/env bash
# Arma el ZIP que Héctor abre en su PC para firmar (FIRMAR.bat): APK sin firmar + apksigner + un Java mínimo
# de Windows, para que no tenga que instalar nada. No lleva ninguna llave: esa se crea y se queda en su PC.
#
# Uso:  bash armar_paquete.sh <secretaria-release-unsigned.apk> <salida.zip> ["Notas para el cliente"] [true si es obligatoria]
# Necesita ANDROID_HOME (build-tools), python3 con zstandard, curl y zip.
set -euo pipefail
apk="$(realpath "${1:?APK sin firmar}")"; zip="$(realpath -m "${2:?ZIP de salida}")"
notas="${3:-Mejoras y correcciones.}"; obligatoria="${4:-false}"
aqui="$(cd "$(dirname "$0")" && pwd)"
bt="$(ls -d "${ANDROID_HOME:?}"/build-tools/* | sort -V | tail -1)"
# jlink de Linux arma el Java de Windows: ambos deben ser la MISMA versión. OpenJDK 21.0.13.1 de conda-forge, con su sha256.
base=https://conda.anaconda.org/conda-forge
win="win-64/openjdk-21.0.13.1-h18f690b_22.conda 321db04536d77cc84b792c7ab44441eab69cafcabd6b69cd6be25af347ce6165"
lin="linux-64/openjdk-21.0.13.1-h2f8d1b8_22.conda 8a74e7dca2bfe1d580b32dae16a061ac868e65694d70f4242df3941ea35798eb"
t="$(mktemp -d)"; trap 'rm -rf "$t"' EXIT
unset JAVA_TOOL_OPTIONS _JAVA_OPTIONS

for p in "win $win" "lin $lin"; do
  read -r n ruta sha <<<"$p"
  curl -fsS "$base/$ruta" -o "$t/$n.conda"
  echo "$sha  $t/$n.conda" | sha256sum -c --quiet
  mkdir "$t/$n"
  python3 -I - "$t/$n.conda" "$t/$n" <<'PY'
import sys, tarfile, zipfile, zstandard
z = zipfile.ZipFile(sys.argv[1])
with z.open(next(x for x in z.namelist() if x.startswith("pkg-"))) as f, \
        zstandard.ZstdDecompressor().stream_reader(f) as r:
    tarfile.open(fileobj=r, mode="r|").extractall(sys.argv[2], filter="tar")
PY
done

k="$t/Firmar Secretaria VIP"; mkdir "$k"
"$t/lin/lib/jvm/bin/jlink" --module-path "$t/win/Library/lib/jvm/jmods" \
  --add-modules java.base,java.logging,java.xml,jdk.crypto.ec,jdk.localedata --include-locales=es,en \
  --strip-debug --no-header-files --no-man-pages --compress=zip-9 --output "$k/java"
cp "$bt/lib/apksigner.jar" "$k/"
cp "$apk" "$k/secretaria-vip-sin-firmar.apk"
sed 's/$/\r/' "$aqui/FIRMAR.bat" > "$k/FIRMAR.bat"
{ printf '\xef\xbb\xbf'; sed 's/$/\r/' "$aqui/firmar.ps1"; } > "$k/firmar.ps1"
datos="$("$bt/aapt2" dump badging "$apk" | sed -n 1p)"
grep -q "name='pe.secretariavip.app'" <<<"$datos" || { echo "Paquete inesperado: $datos"; exit 1; }
python3 - "$k/version-info.json" "$datos" "$(sha256sum "$apk" | cut -d' ' -f1)" "$notas" "$obligatoria" <<'PY'
import json, re, sys
ruta, datos, sha, notas, obligatoria = sys.argv[1:]
json.dump({"version_codigo": int(re.search(r"versionCode='(\d+)'", datos)[1]),
           "version_nombre": re.search(r"versionName='([^']*)'", datos)[1],
           "sha256_sin_firmar": sha, "notas": notas, "obligatoria": obligatoria == "true"},
          open(ruta, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
PY
rm -f "$zip"; (cd "$t" && zip -qr -1 "$zip" "Firmar Secretaria VIP")
echo "Listo: $zip ($(du -h "$zip" | cut -f1))"
