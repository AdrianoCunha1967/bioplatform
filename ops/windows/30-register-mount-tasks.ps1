<#
  BioPlatform - registra UMA tarefa agendada por unidade para montar no logon (atraso 30 s, nao elevada, bateria ok).
  RASCUNHO IA. Fonte: Microsoft Learn (New-ScheduledTaskTrigger, LogonTrigger.Delay, ScheduledTaskSettingsSet).
  Uso: pwsh -NoProfile -File .\30-register-mount-tasks.ps1 -Letter X -RemotePath 'biolaw-vps:/srv/backups/biolaw-platform' -VolName '\\biolaw-vps\backups' [-Apply]
  SOMENTE LEITURA por padrao (--read-only sempre). Montagem gravavel so com -Writable explicito (nao recomendado para backups).
  -ReadOnly e aceito por compatibilidade e nao muda nada.
  Reversao: .\90-rollback.ps1 -RemoveTasks
  Observacao: o 1Password precisa estar desbloqueado para o ssh.exe obter a chave. Faca primeiro o piloto manual (20-...).
#>
param(
  [Parameter(Mandatory)][ValidatePattern('^[A-Za-z]$')][string]$Letter,
  [Parameter(Mandatory)][string]$RemotePath,
  [Parameter(Mandatory)][string]$VolName,
  [switch]$ReadOnly,   # compatibilidade: somente leitura ja e o padrao
  [switch]$Writable,   # unico jeito de montar gravavel
  [switch]$Apply
)
$ErrorActionPreference = 'Stop'
if ($Writable -and $ReadOnly) { throw 'Use -Writable OU -ReadOnly, nao os dois.' }
if ($Writable) { Write-Warning 'MONTAGEM GRAVAVEL (-Writable): alteracoes e exclusoes feitas na unidade podem chegar aos backups da VPS.' }
$user   = "$env:USERDOMAIN\$env:USERNAME"
$rclone = (Get-Command rclone -ErrorAction Stop).Source
# O atalho do WinGet (Links\rclone.exe) e um link simbolico; a tarefa agendada falhou com ele (LastTaskResult 1, sem log).
# Usa o executavel real. Depois de 'winget upgrade rclone', rode este script de novo com -Apply (a pasta muda de versao).
$lnk = Get-Item $rclone
if ($lnk.LinkType -eq 'SymbolicLink' -and $lnk.Target) { $rclone = [string]$lnk.Target }
$log    = "$env:LOCALAPPDATA\rclone"
$ro     = if ($Writable) { '' } else { '--read-only' }
$arg    = "mount `"$RemotePath`" ${Letter}: --network-mode --volname `"$VolName`" --vfs-cache-mode writes --dir-cache-time 30s --log-level INFO --log-file `"$log\mount-$Letter.log`" $ro".Trim()
$name   = "Biolaw VPS montar $Letter"
"[plano] tarefa '$name' (usuario $user, no logon, atraso PT30S, RunLevel Limited, sem limite de tempo, bateria permitida)"
"         $rclone $arg"
if (-not $Apply) { "[simulacao] nada foi registrado. Rode com -Apply."; return }

if (Test-Path "${Letter}:\") { throw "A unidade ${Letter}: ja esta em uso (feche o piloto com Ctrl+C e confirme Get-Process rclone vazio antes de registrar a tarefa)." }
New-Item -ItemType Directory -Force $log | Out-Null
$a = New-ScheduledTaskAction -Execute $rclone -Argument $arg
$t = New-ScheduledTaskTrigger -AtLogOn -User $user; $t.Delay = 'PT30S'
$p = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -RunOnlyIfNetworkAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $name -Action $a -Trigger $t -Principal $p -Settings $s -Description 'rclone mount SFTP via OpenSSH/1Password pela Tailscale' -Force | Out-Null
Start-ScheduledTask -TaskName $name
Start-Sleep -Seconds 25
$info = Get-ScheduledTaskInfo -TaskName $name
"Resultado da tarefa (LastTaskResult): $($info.LastTaskResult)  (0 ou 267009 = ok ou em execucao)"
"${Letter}: acessivel? " + (Test-Path "${Letter}:\")
"log: $log\mount-$Letter.log"
Get-ScheduledTask -TaskName $name | Select-Object TaskName, State | Format-Table -AutoSize
if ($info.LastTaskResult -notin 0, 267009) { Write-Warning 'A tarefa nao ficou em execucao: leia o log antes de seguir.' }
