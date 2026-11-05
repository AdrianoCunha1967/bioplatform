<#
  BioPlatform - monta X: (backups da VPS, SOMENTE LEITURA) no logon pela pasta Inicializar do Windows.
  RASCUNHO IA. Substitui a tarefa agendada (30-...): nesta maquina o Agendador devolveu LastTaskResult 1 ate para
  'cmd /c whoami' iniciado por Start-ScheduledTask, sem log. A pasta Inicializar roda na sessao interativa do usuario,
  onde o 1Password (pipe openssh-ssh-agent) e o WinFsp funcionam.
  Uso:
    pwsh -NoProfile -File .\31-startup-mount.ps1 -Install      # grava o lancador e o atalho, remove a tarefa antiga, monta agora
    pwsh -NoProfile -File .\31-startup-mount.ps1 -Uninstall    # remove atalho e lancador e desmonta
  Depende de: alias SSH 'biolaw-vps-<usuario>' (criado pelo 20, com a SUA conta Linux e a chave do SEU 1Password) e remote rclone 'biolaw-vps'.
  Sem repeticao automatica: se o 1Password ainda estiver bloqueado 30 s apos o logon, o mount falha; desbloqueie e rode -Install de novo.
#>
param([switch]$Install, [switch]$Uninstall, [ValidatePattern('^[A-Za-z]$')][string]$Letter = 'X',
      [string]$RemotePath = 'biolaw-vps:/srv/backups/biolaw-platform', [string]$VolName = '\\biolaw-vps\backups')
$ErrorActionPreference = 'Stop'
$dir      = Join-Path $env:LOCALAPPDATA 'rclone'
$launcher = Join-Path $dir "montar-$Letter.ps1"
$lnkPath  = Join-Path ([Environment]::GetFolderPath('Startup')) "Biolaw VPS montar $Letter.lnk"
$oldTask  = "Biolaw VPS montar $Letter"

if ($Uninstall) {
  Remove-Item $lnkPath, $launcher -ErrorAction SilentlyContinue
  Get-CimInstance Win32_Process -Filter "Name='rclone.exe'" | Where-Object { $_.CommandLine -like "* ${Letter}: *" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
  "removido: atalho, lancador e montagem ${Letter}:"; return
}
if (-not $Install) { "Use -Install ou -Uninstall."; return }

New-Item -ItemType Directory -Force $dir | Out-Null
# Linha de comando do rclone montada AQUI, como UMA string: Start-Process junta arrays com espaco e nao poe aspas
# (Microsoft Learn, Start-Process). Cada valor vai entre aspas duplas; barras invertidas finais sao dobradas para
# nao escapar a aspa de fechamento; aspas duplas dentro do valor sao recusadas.
function ConvertTo-QuotedArg([string]$v) {
  if ($v.Contains('"')) { throw "valor com aspas duplas nao suportado: $v" }
  '"' + ($v -replace '(\\+)$', '$1$1') + '"'
}
$argLine = 'mount {0} {1}: --network-mode --volname {2} --read-only --dir-cache-time 30s --log-level INFO --log-file {3}' -f `
  (ConvertTo-QuotedArg $RemotePath), $Letter, (ConvertTo-QuotedArg $VolName), (ConvertTo-QuotedArg (Join-Path $dir "mount-$Letter.log"))
$argLit = $argLine -replace "'", "''"   # vai dentro de literal com aspas simples no lancador
# Lancador: espera 30 s no logon (rede e 1Password), nao duplica, resolve o rclone real a cada execucao (sobrevive a winget upgrade).
$launcherText = @"
param([int]`$Delay = 30)
Start-Sleep -Seconds `$Delay
if (Test-Path '${Letter}:\') { exit 0 }
`$r = (Get-Command rclone -ErrorAction Stop).Source
`$i = Get-Item `$r; if (`$i.LinkType -eq 'SymbolicLink' -and `$i.Target) { `$r = [string]`$i.Target }
Start-Process -FilePath `$r -ArgumentList '$argLit' -WindowStyle Hidden
"@
$launcherText | Set-Content -Path $launcher -Encoding utf8

$pwsh = (Get-Command pwsh -ErrorAction Stop).Source
$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($lnkPath)
$sc.TargetPath = $pwsh
$sc.Arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$launcher`""
$sc.WindowStyle = 7
$sc.Description = 'Monta X: (backups da VPS BioPlatform, somente leitura) via rclone + 1Password + Tailscale'
$sc.Save()
"atalho: $lnkPath"; "lancador: $launcher"

if (Get-ScheduledTask -TaskName $oldTask -ErrorAction SilentlyContinue) {
  Unregister-ScheduledTask -TaskName $oldTask -Confirm:$false; "tarefa agendada antiga removida: $oldTask"
}
# Teste agora, sem esperar o logon
& $pwsh -NoProfile -ExecutionPolicy Bypass -File $launcher -Delay 0
$ok = $false; for ($k = 0; $k -lt 20 -and -not $ok; $k++) { $ok = Test-Path "${Letter}:\"; if (-not $ok) { [void][Threading.Thread]::CurrentThread.Join(1000) } }
"${Letter}: montado? $ok"
if ($ok) {
  try { Set-Content "${Letter}:\.teste-escrita" 'x' -ErrorAction Stop; Write-Warning 'ESCRITA PERMITIDA: verifique --read-only' }
  catch { 'escrita negada: somente leitura confirmado' }
}
