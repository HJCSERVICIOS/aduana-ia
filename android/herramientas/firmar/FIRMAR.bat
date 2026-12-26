@echo off
title Firmar Secretaria VIP
cd /d "%~dp0"
if not exist "%~dp0java\bin\keytool.exe" (
  echo.
  echo  Primero descomprima el ZIP: clic derecho, "Extraer todo", y abra FIRMAR desde la carpeta nueva.
  echo.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0firmar.ps1"
echo.
pause
