# Firma la APK de Secretaria VIP en la PC de Héctor (docs/seguridad-apk.md, punto 2).
# La primera vez crea la llave; las siguientes usa la misma. La llave y su clave NUNCA salen de esta PC.
# Compatible con Windows PowerShell 5.1. Este archivo se guarda en UTF-8 con BOM para que se vean las tildes.
param(
  [string]$Carpeta = (Join-Path $HOME 'LlaveSecretariaVIP'),
  [string]$Java = (Join-Path $PSScriptRoot 'java')
)
$ErrorActionPreference = 'Stop'
$alias = 'secretaria-vip'
$llave = Join-Path $Carpeta 'secretaria-vip.p12'
$bin = Join-Path $Java 'bin'
$keytool = Join-Path $bin 'keytool'
$javaExe = Join-Path $bin 'java'
$apksigner = Join-Path $PSScriptRoot 'apksigner.jar'
$entrada = Join-Path $PSScriptRoot 'secretaria-vip-sin-firmar.apk'
$salida = Join-Path $PSScriptRoot 'LISTO'

function Salir([string]$texto) { Write-Host "`n  $texto`n" -ForegroundColor Red; exit 1 }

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

if (-not (Test-Path $entrada)) { Salir 'Falta el archivo secretaria-vip-sin-firmar.apk en esta carpeta.' }
$info = Get-Content (Join-Path $PSScriptRoot 'version-info.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ((Get-FileHash $entrada -Algorithm SHA256).Hash.ToLower() -ne $info.sha256_sin_firmar) {
  Salir 'La app de esta carpeta no es la que preparó Claude (está incompleta o cambiada). No se firma.'
}

try {
  Write-Host "`n  FIRMAR SECRETARIA VIP  (versión $($info.version_nombre))`n" -ForegroundColor Cyan
  if (-not (Test-Path $llave)) {
    Write-Host '  En esta PC todavía no hay llave. Se crea UNA sola vez en la vida de la app.'
    Write-Host '  Si ya creó una antes, cierre esta ventana y búsquela en su USB: con otra llave,'
    Write-Host "  los clientes que ya tienen la app no podrían actualizarla.`n"
    if ((Read-Host '  Para crearla escriba CREAR y pulse Enter').Trim().ToUpper() -ne 'CREAR') { Salir 'No se creó nada.' }
    Write-Host "`n  Invente una clave de 12 o más letras y números, sin tildes ni eñes. No se verá mientras escribe."
    Write-Host "  Anótela en papel: si se pierde, nadie la puede recuperar.`n"
    while ($true) {
      $clave = Pedir 'Clave nueva'
      if ($clave -cnotmatch '^[A-Za-z0-9._-]{12,64}$') { Write-Host '  Deben ser 12 o más letras y números, sin espacios.' -ForegroundColor Yellow; continue }
      if ((Pedir 'Repita la clave') -cne $clave) { Write-Host '  No son iguales. Otra vez.' -ForegroundColor Yellow; continue }
      break
    }
    $env:CLAVE_LLAVE = $clave
    New-Item -ItemType Directory -Force $Carpeta | Out-Null
    Write-Host "`n  Creando la llave (puede tardar un minuto)..."
    & $keytool -genkeypair -keystore $llave -storetype PKCS12 -storepass:env CLAVE_LLAVE -alias $alias `
      -keyalg RSA -keysize 4096 -sigalg SHA256withRSA -validity 10000 -dname 'CN=Secretaria VIP, O=Secretaria VIP, C=PE'
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $llave)) { Salir 'No se pudo crear la llave.' }
    $nueva = $true
  } else {
    $env:CLAVE_LLAVE = Pedir 'Clave de su llave'
    $nueva = $false
  }

  $huella = Huella
  if (-not $huella) { Salir 'Esa clave no abre la llave. Vuelva a abrir FIRMAR e intente otra vez.' }

  Write-Host '  Firmando la app...'
  New-Item -ItemType Directory -Force $salida | Out-Null
  $apk = Join-Path $salida 'secretaria-vip.apk'
  & $javaExe -jar $apksigner sign --ks $llave --ks-type PKCS12 --ks-key-alias $alias --ks-pass env:CLAVE_LLAVE `
    --v2-signing-enabled true --v3-signing-enabled true --v4-signing-enabled false --in $entrada --out $apk
  if ($LASTEXITCODE -ne 0) { Salir 'No se pudo firmar la app.' }

  $revision = (& $javaExe -jar $apksigner verify --print-certs $apk) -join "`n"
  if ($LASTEXITCODE -ne 0 -or -not $revision.Contains($huella)) { Salir 'La firma no se pudo comprobar. No use este archivo.' }

  $version = [ordered]@{
    version_codigo = $info.version_codigo; version_nombre = $info.version_nombre
    sha256 = (Get-FileHash $apk -Algorithm SHA256).Hash.ToLower(); firma_sha256 = $huella
    notas = $info.notas; obligatoria = $info.obligatoria
  } | ConvertTo-Json
  [IO.File]::WriteAllText((Join-Path $salida 'version.json'), $version, (New-Object System.Text.UTF8Encoding($false)))

  Write-Host "`n  LISTO: la app quedó firmada con su llave." -ForegroundColor Green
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
if ($env:OS -eq 'Windows_NT') { Start-Process explorer.exe $salida; if ($nueva) { Start-Process explorer.exe $Carpeta } }
