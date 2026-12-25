#!/usr/bin/env bash
# Instala una app ya compilada en el iPhone simulado, la abre y toma una captura.
# Uso: capturas.sh <id-simulador> <ruta .app> <bundle id> <archivo.png>
set -euo pipefail
SIM="$1"; APP="$2"; ID="$3"; PNG="$4"
xcrun simctl boot "$SIM" 2>/dev/null || true
xcrun simctl bootstatus "$SIM" -b
xcrun simctl status_bar "$SIM" override --time 9:41 --batteryState charged --batteryLevel 100 --cellularBars 4 || true
xcrun simctl install "$SIM" "$APP"
xcrun simctl launch "$SIM" "$ID"
sleep 6
mkdir -p "$(dirname "$PNG")"
xcrun simctl io "$SIM" screenshot "$PNG"
xcrun simctl terminate "$SIM" "$ID" || true
