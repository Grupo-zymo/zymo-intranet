# En SERVERAPP-01 (PowerShell, como ZYMOADMIN). Respaldo diario de SISLOGIC al servidor nuevo.
#   1ª vez: .\sislogic-subir.ps1  -> crea la llave y muestra la línea pública para sislogic-acceso.sh
#   Después (tarea programada): gbak -> valida restaurando a un temporal -> sube por SFTP -> retención.
# La clave de SYSDBA NO va aquí: se lee de $base\.clave-sysdba (un archivo de una línea, ACL solo Administradores/SYSTEM).
param(
  [string]$Base = 'C:\proyectos_IyD\respaldos_sislogic',
  [string]$Fdb = 'C:\WMS\BD\SISLOGIC.FDB',
  [string]$Destino = '192.168.1.21',
  [int]$KeepLocal = 3,
  [int]$KeepRemoto = 14
)
$ErrorActionPreference = 'Stop'
$gbak = 'C:\Program Files\Firebird\Firebird_5_0\gbak.exe'
$llave = "$Base\.llave\sislogic_subir"
New-Item -ItemType Directory -Force "$Base\.llave", "$Base\fbk" | Out-Null
if (-not (Test-Path $llave)) {
  ssh-keygen -q -t ed25519 -N '""' -C 'sislogic@SERVERAPP-01' -f $llave
  icacls "$Base\.llave" /inheritance:r /grant:r "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-18:(OI)(CI)F" | Out-Null
  Write-Output 'Llave creada. Pasa esta linea PUBLICA a: sudo bash sislogic-acceso.sh "<linea>"'; Get-Content "$llave.pub"; return
}
$log = "$Base\subir.log"
function Log($m) { "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')  $m" | Add-Content $log }
$nombre = "SISLOGIC-$(Get-Date -Format 'yyyyMMdd-HHmm').fbk"
$fbk = "$Base\fbk\$nombre"
$tmpFdb = "$Base\verif.fdb"
try {
  $env:ISC_USER = 'SYSDBA'; $env:ISC_PASSWORD = (Get-Content "$Base\.clave-sysdba" -TotalCount 1).Trim()
  # 1) respaldo (service manager: consistente con la base en uso)
  & $gbak -b -se localhost:service_mgr $Fdb $fbk
  if ($LASTEXITCODE -ne 0) { throw "gbak -b falló ($LASTEXITCODE)" }
  # 2) validar: un .fbk que no restaura no sirve. Se restaura a un temporal y se borra.
  & $gbak -c -rep $fbk $tmpFdb | Out-Null
  $rc = $LASTEXITCODE; Remove-Item $tmpFdb -Force -ErrorAction SilentlyContinue
  if ($rc -ne 0) { throw "el respaldo no restaura ($rc); no se sube" }
  # 3) subir y aplicar retención en el destino (solo SFTP, sin shell)
  $sftp = @('-q', '-F', 'NUL', '-o', "UserKnownHostsFile=$Base/.llave/known_hosts", '-i', $llave, '-o', 'StrictHostKeyChecking=accept-new', '-o', 'BatchMode=yes')
  $dest = "respaldo_sislogic@$Destino"
  "put `"$($fbk -replace '\\','/')`" sislogic/$nombre.parcial`nrename sislogic/$nombre.parcial sislogic/$nombre" | sftp @sftp -b - $dest
  if ($LASTEXITCODE -ne 0) { throw "sftp falló ($LASTEXITCODE)" }
  $lista = "ls -1 sislogic" | sftp @sftp -b - $dest 2>$null | Where-Object { $_ -match 'SISLOGIC-\d{8}-\d{4}\.fbk$' } | ForEach-Object { Split-Path $_ -Leaf } | Sort-Object -Descending
  $viejos = $lista | Select-Object -Skip $KeepRemoto
  if ($viejos) { ($viejos | ForEach-Object { "rm sislogic/$_" }) -join "`n" | sftp @sftp -b - $dest | Out-Null }
  Get-ChildItem "$Base\fbk" -Filter *.fbk | Sort-Object Name -Descending | Select-Object -Skip $KeepLocal | Remove-Item -Force
  Log "OK $nombre ($([math]::Round((Get-Item $fbk).Length/1MB,1)) MB); en destino: $(@($lista).Count - @($viejos).Count)"
  Remove-Item "$Base\ULTIMO_FALLO.txt" -ErrorAction SilentlyContinue
} catch {
  Log "ERROR: $($_.Exception.Message)"; Get-Date | Out-File "$Base\ULTIMO_FALLO.txt"; exit 1
} finally { Remove-Item Env:ISC_PASSWORD -ErrorAction SilentlyContinue; Remove-Item $tmpFdb -Force -ErrorAction SilentlyContinue }
