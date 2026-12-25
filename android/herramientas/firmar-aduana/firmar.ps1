# Firma la APK de Aduana IA en la PC de Héctor. Llave propia: no es la de Secretaria VIP ni la toca.
# La primera vez crea la llave; las siguientes usa la misma. La llave y su clave NUNCA salen de esta PC.
# Compatible con Windows PowerShell 5.1. armar_paquete.sh lo guarda en UTF-8 con BOM para que se vean las tildes.
param(
  [string]$Carpeta = (Join-Path $HOME 'LlaveAduanaIA'),
  [string]$Java = (Join-Path $PSScriptRoot 'java')
)
$ErrorActionPreference = 'Stop'
$alias = 'aduana-ia'
$llave = Join-Path $Carpeta 'aduana-ia.p12'
$bin = Join-Path $Java 'bin'
$keytool = Join-Path $bin 'keytool'
$javaExe = Join-Path $bin 'java'
$apksigner = Join-Path $PSScriptRoot 'apksigner.jar'
$entrada = Join-Path $PSScriptRoot 'aduana-ia-sin-firmar.apk'
$salida = Join-Path $PSScriptRoot 'LISTO'

function Salir([string]$texto) { Write-Host "`n  $texto`n" -ForegroundColor Red; exit 1 }

# Nada de lo que se escribe en esta ventana se ve: ni la tecla de confirmar ni la clave (solo asteriscos).
function Confirmar {
  while ($true) {
    $t = [Console]::ReadKey($true)
    if ($t.Key -eq 'Escape') { return $false }
    if ($t.Key -eq 'Enter') { return $true }
    Write-Host '  Todavía NO escriba la clave. Pulse Enter para continuar o Esc para salir.' -ForegroundColor Yellow
    Start-Sleep -Milliseconds 300
    while ([Console]::KeyAvailable) { [void][Console]::ReadKey($true) }
  }
}

function Pedir([string]$texto) {
  $s = Read-Host "  $texto" -AsSecureString
  (New-Object System.Net.NetworkCredential('', $s)).Password
}

function Huella {
  $lineas = & $keytool '-J-Duser.language=en' -list -v -keystore $llave -storetype PKCS12 -alias $alias -storepass:env CLAVE_LLAVE
  if ($LASTEXITCODE -ne 0) { return '' }
  $m = [regex]::Match(($lineas -join "`n"), 'SHA256:\s*([0-9A-F:]{95})')
  if ($m.Success) { $m.Groups[1].Value.Replace(':', '').ToLower() } else { '' }
}

if (-not (Test-Path $entrada)) { Salir 'Falta el archivo aduana-ia-sin-firmar.apk en esta carpeta.' }
$info = Get-Content (Join-Path $PSScriptRoot 'version-info.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ((Get-FileHash $entrada -Algorithm SHA256).Hash.ToLower() -ne $info.sha256_sin_firmar) {
  Salir 'La app de esta carpeta no es la que preparó Claude (está incompleta o cambiada). No se firma.'
}

try {
  Write-Host "`n  FIRMAR ADUANA IA  (versión $($info.version_nombre))`n" -ForegroundColor Cyan
  $nueva = -not (Test-Path $llave)
  if ($nueva) {
    Write-Host '  PASO 1 de 2: confirmar' -ForegroundColor Cyan
    Write-Host '  Se va a crear la llave de ADUANA IA. Es distinta de la de Secretaria VIP, que no se toca.'
    Write-Host '  Se crea UNA sola vez. Si ya creó la de Aduana antes, pulse Esc y búsquela en su USB:'
    Write-Host "  con otra llave, los clientes que ya tienen la app no podrían actualizarla.`n"
    Write-Host '  Aquí NO se escribe nada. Solo pulse la tecla Enter para continuar.' -ForegroundColor Yellow
    if (-not (Confirmar)) { Salir 'No se creó nada.' }

    Write-Host "`n  PASO 2 de 2: inventar la clave" -ForegroundColor Cyan
    Write-Host '  12 o más letras y números, sin espacios, tildes ni eñes. Que NO sea la de Secretaria VIP.'
    Write-Host '  Al escribir solo verá asteriscos (*). Es normal.'
    Write-Host "  Anótela en papel como «Aduana IA»: si se pierde, nadie la puede recuperar.`n"
    while ($true) {
      $clave = Pedir 'Clave nueva de Aduana'
      if ($clave -cnotmatch '^[A-Za-z0-9._-]{12,64}$') { Write-Host '  Deben ser 12 o más letras y números, sin espacios.' -ForegroundColor Yellow; continue }
      if ((Pedir 'Repita la clave') -cne $clave) { Write-Host '  No son iguales. Otra vez.' -ForegroundColor Yellow; continue }
      break
    }
    $env:CLAVE_LLAVE = $clave
    New-Item -ItemType Directory -Force $Carpeta | Out-Null
    Write-Host "`n  Creando la llave (puede tardar un minuto)..."
    & $keytool -genkeypair -keystore $llave -storetype PKCS12 -storepass:env CLAVE_LLAVE -alias $alias `
      -keyalg RSA -keysize 4096 -sigalg SHA256withRSA -validity 10000 -dname 'CN=Aduana IA, O=Aduana IA, C=PE'
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $llave)) { Salir 'No se pudo crear la llave.' }
  } else {
    Write-Host "  Al escribir solo verá asteriscos (*). Es normal.`n"
    $env:CLAVE_LLAVE = Pedir 'Clave de su llave de ADUANA IA'
  }

  $huella = Huella
  if (-not $huella) { Salir 'Esa clave no abre la llave de Aduana IA. Vuelva a abrir FIRMAR e intente otra vez.' }

  Write-Host '  Firmando la app...'
  New-Item -ItemType Directory -Force $salida | Out-Null
  $apk = Join-Path $salida 'aduana-ia.apk'
  & $javaExe -jar $apksigner sign --ks $llave --ks-type PKCS12 --ks-key-alias $alias --ks-pass env:CLAVE_LLAVE `
    --v2-signing-enabled true --v3-signing-enabled true --v4-signing-enabled false --in $entrada --out $apk
  if ($LASTEXITCODE -ne 0) { Salir 'No se pudo firmar la app.' }

  $revision = (& $javaExe -jar $apksigner verify --print-certs $apk) -join "`n"
  if ($LASTEXITCODE -ne 0 -or -not $revision.Contains($huella)) { Salir 'La firma no se pudo comprobar. No use este archivo.' }

  Write-Host "`n  LISTO: Aduana IA quedó firmada con su llave." -ForegroundColor Green
  Write-Host "  App firmada:  $apk"
  if ($nueva) {
    Write-Host "`n  AHORA, para no perder su llave:" -ForegroundColor Yellow
    Write-Host "  1. Copie la carpeta $Carpeta a un USB y guárdelo."
    Write-Host '  2. Guarde el papel con la clave en otro lugar, no junto al USB.'
    Write-Host '  3. No mande esa carpeta ni la clave por WhatsApp, correo o chat, tampoco a Claude.'
  }
} finally {
  Remove-Item Env:CLAVE_LLAVE -ErrorAction SilentlyContinue
}
if ($env:OS -eq 'Windows_NT') { Start-Process explorer.exe "`"$salida`""; if ($nueva) { Start-Process explorer.exe "`"$Carpeta`"" } }
