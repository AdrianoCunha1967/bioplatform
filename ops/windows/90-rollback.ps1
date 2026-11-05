<#
  BioPlatform - reversao da montagem no Windows. Simulacao por padrao.
  RASCUNHO IA. NAO remove o atalho/lancador do 31 (use: .\31-startup-mount.ps1 -Uninstall). 'Stop-Process -Name rclone' encerra TODOS os rclone do usuario.
  Uso: pwsh -NoProfile -File .\90-rollback.ps1 [-RemoveTasks] [-RemoveRemote] [-RestoreSshConfig "<caminho do .bak>"] [-UninstallWinFsp] [-Apply]
#>
param(
  [switch]$RemoveTasks, [switch]$RemoveRemote, [string]$RestoreSshConfig = '', [switch]$UninstallWinFsp, [switch]$Apply
)
$ErrorActionPreference = 'Stop'
function Do-It($desc, [scriptblock]$sb) { if ($Apply) { "+ $desc"; & $sb } else { "[simulacao] $desc" } }

Do-It 'desmontar: Stop-Process -Name rclone' { Stop-Process -Name rclone -ErrorAction SilentlyContinue }
if ($RemoveTasks)  { Do-It "remover tarefas 'Biolaw VPS montar*'" { Get-ScheduledTask -TaskName 'Biolaw VPS montar*' -ErrorAction SilentlyContinue | Unregister-ScheduledTask -Confirm:$false } }
if ($RemoveRemote) { Do-It "remover remote rclone 'biolaw-vps'" { rclone config delete biolaw-vps } }
if ($RestoreSshConfig) { Do-It "restaurar $env:USERPROFILE\.ssh\config a partir de $RestoreSshConfig" { Copy-Item $RestoreSshConfig "$env:USERPROFILE\.ssh\config" -Force } }
if ($UninstallWinFsp)  { Do-It 'winget uninstall --id WinFsp.WinFsp --exact --silent (UAC)' { winget uninstall --id WinFsp.WinFsp --exact --silent } }
if (-not $Apply) { "[simulacao] nada foi alterado. Rode com -Apply." }
"Verificacao: net use ; Get-ScheduledTask -TaskName 'Biolaw VPS montar*' ; Get-Service WinFsp.Launcher"
