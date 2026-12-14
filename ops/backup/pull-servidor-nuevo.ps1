# Trae a ESTE computador la última copia cifrada del servidor nuevo (iyd-server-zymo) y la última de SISLOGIC.
# Cuenta de solo lectura `respaldo_pc` (ver pc-acceso.sh). Sustituye a pull-backups.ps1, que bajaba del servidor antiguo.
# Cada copia queda en su carpeta con la fecha del servidor (UTC); se omiten los modelos de ollama (6,7 GB, se bajan de internet).
#
#   .\pull-servidor-nuevo.ps1                     # a C:\Respaldos-Zymo-Nuevo, conserva las últimas 7
param(
  [string]$Dest = "C:\Respaldos-Zymo-Nuevo",
  [int]$Keep = 7,
  [string]$Server = "192.168.1.21",
  [string]$Key = "$HOME\.ssh\respaldo_pc",
  [string]$Excluir = "vol_zymo-voz_ollama",     # regex de archivos que no se bajan
  [string]$OneDrive = "",                        # carpeta de OneDrive para la copia .7z cifrada con contraseña
  [string]$PasswordFile = "",                    # contraseña del .7z protegida con DPAPI (ver register-pull-task.ps1)
  [int]$KeepOneDrive = 2
)
$ErrorActionPreference = "Stop"
# ServerAlive*: si el PC se suspende y la conexión muere, sftp falla en ~1 min en vez de colgarse
$sftpOpts = @("-q", "-i", $Key, "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20",
              "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=4", "-o", "StrictHostKeyChecking=accept-new")
New-Item -ItemType Directory -Force $Dest | Out-Null
$log = Join-Path $Dest "pull.log"
function Log($m) { "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')  $m" | Tee-Object -FilePath $log -Append | Write-Host }
function InvocarSftp($comandos) {   # devuelve la salida; lanza error si sftp falla
  $b = Join-Path $env:TEMP "sftp-$PID.txt"
  [IO.File]::WriteAllLines($b, [string[]]$comandos)
  $r = sftp @sftpOpts -b $b "respaldo_pc@$Server" 2>&1
  $code = $LASTEXITCODE; Remove-Item $b -Force -ErrorAction SilentlyContinue
  if ($code -ne 0) { throw "sftp falló (código $code): $($r | Select-Object -Last 2)" }
  $r
}
$tmp = $null
try {
  Log "inicio: $Server -> $Dest"
  # 1) última carpeta de respaldo del servidor
  $dirs = @(InvocarSftp @("ls -1 datos") | ForEach-Object { Split-Path "$_" -Leaf } | Where-Object { $_ -match '^\d{4}-\d{2}-\d{2}_\d{4}$' } | Sort-Object)
  if (-not $dirs) { throw "el servidor no tiene carpetas de respaldo" }
  $ultimo = $dirs[-1]
  $edad = ((Get-Date).ToUniversalTime() - [datetime]::ParseExact($ultimo, "yyyy-MM-dd_HHmm", $null)).TotalHours
  if ($edad -gt 14) { Log "ATENCION: la copia más reciente del servidor tiene $([int]$edad) h (se espera una cada 6 h)" }
  if (Test-Path (Join-Path $Dest $ultimo)) { Log "sin cambios: $ultimo ya está en este equipo"; return }

  # 2) lista con tamaños (para comprobar la descarga) y descarga
  $rx = '^\S+\s+\S+\s+\S+\s+\S+\s+(\d+)\s+\S+\s+\d+\s+\S+\s+(.+)$'
  $esperados = @(InvocarSftp @("ls -l datos/$ultimo") | ForEach-Object { if ("$_" -match $rx) { [pscustomobject]@{ Tam = [int64]$Matches[1]; Nombre = (Split-Path $Matches[2] -Leaf) } } } |
    Where-Object { $_.Nombre -match '\.age$' -and $_.Nombre -notmatch $Excluir })
  if ($esperados.Count -lt 30) { throw "el servidor lista solo $($esperados.Count) archivos" }
  $fbk = @(InvocarSftp @("ls -1 sislogic") | ForEach-Object { Split-Path "$_" -Leaf } | Where-Object { $_ -match '^SISLOGIC-\d{8}-\d{4}\.fbk$' } | Sort-Object) | Select-Object -Last 1
  $tmp = Join-Path $Dest ".recibiendo-$ultimo"
  New-Item -ItemType Directory -Force $tmp | Out-Null
  $cmds = @($esperados | ForEach-Object { "get `"datos/$ultimo/$($_.Nombre)`" `"$((Join-Path $tmp $_.Nombre) -replace '\\','/')`"" })
  if ($fbk) { $cmds += "get `"sislogic/$fbk`" `"$((Join-Path $tmp $fbk) -replace '\\','/')`"" }
  InvocarSftp $cmds | Out-Null

  # 3) comprobar que cada archivo llegó completo
  foreach ($e in $esperados) {
    $f = Join-Path $tmp $e.Nombre
    if (-not (Test-Path $f) -or (Get-Item $f).Length -ne $e.Tam) { throw "archivo incompleto: $($e.Nombre)" }
  }
  Rename-Item $tmp (Join-Path $Dest $ultimo); $tmp = $null
  $mb = [math]::Round(((Get-ChildItem (Join-Path $Dest $ultimo) -Recurse -File | Measure-Object Length -Sum).Sum) / 1MB, 1)
  Log "OK: $ultimo ($($esperados.Count) archivos cifrados, SISLOGIC: $fbk, $mb MB)"

  # 3b) copia cifrada a OneDrive (si se pidió). Un fallo aquí no invalida la descarga local.
  if ($OneDrive) {
    try {
      $sevenZip = @("C:\Program Files\7-Zip\7z.exe", "$env:LOCALAPPDATA\Programs\7-Zip\7z.exe", (Get-Command 7z -ErrorAction SilentlyContinue).Source) |
        Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
      if (-not $sevenZip) { throw "7-Zip no está instalado" }
      if (-not $PasswordFile -or -not (Test-Path $PasswordFile)) { throw "falta el archivo de contraseña: $PasswordFile" }
      $sec = Get-Content $PasswordFile | ConvertTo-SecureString
      $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
      New-Item -ItemType Directory -Force $OneDrive | Out-Null
      $tmp7z = Join-Path $Dest ".onedrive-$ultimo.7z"       # se arma fuera de OneDrive y se mueve al terminar
      & $sevenZip a -t7z -mx=0 -mhe=on "-p$plain" $tmp7z (Join-Path (Join-Path $Dest $ultimo) "*") | Out-Null   # -mx=0: los .age ya vienen comprimidos y cifrados
      if ($LASTEXITCODE -ne 0) { throw "7-Zip falló (código $LASTEXITCODE)" }
      Move-Item $tmp7z (Join-Path $OneDrive "respaldos-zymo-nuevo-$ultimo.7z") -Force
      Get-ChildItem $OneDrive -Filter "respaldos-zymo-nuevo-*.7z" | Sort-Object Name -Descending | Select-Object -Skip $KeepOneDrive |
        ForEach-Object { Remove-Item $_.FullName -Force; Log "OneDrive: borrada la más antigua: $($_.Name)" }
      Log "OneDrive: respaldos-zymo-nuevo-$ultimo.7z"
    } catch {
      Log "ERROR OneDrive (la descarga local sí quedó): $($_.Exception.Message)"
      Remove-Item (Join-Path $Dest ".onedrive-$ultimo.7z") -Force -ErrorAction SilentlyContinue
    }
  }

  # 4) conservar solo las últimas $Keep descargas
  Get-ChildItem $Dest -Directory | Where-Object { $_.Name -match '^\d{4}-\d{2}-\d{2}_\d{4}$' } |
    Sort-Object Name -Descending | Select-Object -Skip $Keep | ForEach-Object { Remove-Item $_.FullName -Recurse -Force; Log "borrada la más antigua: $($_.Name)" }
}
catch {
  Log "ERROR: $($_.Exception.Message)"
  if ($tmp -and (Test-Path $tmp)) { Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue }
  exit 1
}
