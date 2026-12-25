#!/bin/sh
# Baja las voces Piper (gratis, corren en la VPS) para las notas de voz de la secretaria.
# Uso (en /srv/aduana-ia/servidor):  sh herramientas/bajar_voces_piper.sh
set -e
mkdir -p voces
for v in es/es_MX/claude/high/es_MX-claude-high es/es_MX/ald/medium/es_MX-ald-medium; do
  n=$(basename "$v")
  for ext in onnx onnx.json; do
    [ -s "voces/$n.$ext" ] || curl -sSfL -o "voces/$n.$ext" "https://huggingface.co/rhasspy/piper-voices/resolve/main/$v.$ext"
  done
done
ls -la voces
