#!/usr/bin/env bash
# Baja los modelos de voz que la app de Secretaria VIP necesita para «Secretaria + nombre» y los deja en
# servidor/descargas/modelos/ con modelos.json (nombre, sha256 y tamaño de cada archivo).
# La app los baja de NUESTRO servidor la primera vez (GET /app/modelos/<archivo>) y revisa el sha256.
#
#   bash servidor/herramientas/bajar_modelos_voz.sh          # Whisper tiny (~104 MB): celulares baratos
#   bash servidor/herramientas/bajar_modelos_voz.sh base     # Whisper base (~161 MB): oye mejor los nombres
#
# Licencias (revisadas 19-dic-2026): sherpa-onnx Apache-2.0, Silero VAD MIT, Whisper (OpenAI) MIT.
set -euo pipefail
tam="${1:-tiny}"
case "$tam" in
  tiny) sha_tar="c46116994e539aa165266d96b325252728429c12535eb9d8b6a2b10f129e66b1" ;;
  base) sha_tar="911b2083efd7c0dca2ac3b358b75222660dc09fb716d64fbfc417ba6c99ff3de" ;;
  *) echo "Use tiny o base"; exit 1 ;;
esac
sha_vad="9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6"
url="https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models"
salida="$(cd "$(dirname "$0")/.." && pwd)/descargas/modelos"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
mkdir -p "$salida"

curl -fL --retry 3 -o "$tmp/silero_vad.onnx" "$url/silero_vad.onnx"
echo "$sha_vad  $tmp/silero_vad.onnx" | sha256sum -c -
curl -fL --retry 3 -o "$tmp/w.tar.bz2" "$url/sherpa-onnx-whisper-$tam.tar.bz2"
echo "$sha_tar  $tmp/w.tar.bz2" | sha256sum -c -
tar xjf "$tmp/w.tar.bz2" -C "$tmp"

rm -f "$salida"/*.onnx "$salida"/*.txt
cp "$tmp/silero_vad.onnx" "$salida/"
for f in "$tam-encoder.int8.onnx" "$tam-decoder.int8.onnx" "$tam-tokens.txt"; do
  cp "$tmp/sherpa-onnx-whisper-$tam/$f" "$salida/whisper-${f#$tam-}"
done

python3 - "$salida" "$tam" <<'PY'
import hashlib, json, os, sys
carpeta, tam = sys.argv[1:]
archivos = []
for nombre in ("silero_vad.onnx", "whisper-encoder.int8.onnx", "whisper-decoder.int8.onnx", "whisper-tokens.txt"):
    ruta = os.path.join(carpeta, nombre)
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    archivos.append({"archivo": nombre, "sha256": h.hexdigest(), "bytes": os.path.getsize(ruta)})
json.dump({"whisper": tam, "archivos": archivos}, open(os.path.join(carpeta, "modelos.json"), "w"), indent=2)
print(f"Listo: Whisper {tam}, {sum(a['bytes'] for a in archivos) / 1e6:.0f} MB en {carpeta}")
PY
