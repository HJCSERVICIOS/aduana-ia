#!/usr/bin/env bash
# Corre xcodebuild guardando todo en un registro; si falla, muestra solo los errores y el final.
LOG="$(mktemp)"
if xcodebuild "$@" >"$LOG" 2>&1; then
  grep -E "Test Suite|Executed|\*\* .* SUCCEEDED" "$LOG" | tail -15
else
  echo "---- errores ----"; grep -E "error:|failed|FAILED" "$LOG" | head -60
  echo "---- final ----"; tail -60 "$LOG"; exit 1
fi
