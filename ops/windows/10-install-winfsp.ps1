<#
  BioPlatform - instala o WinFsp (unico pre-requisito do rclone mount; o rclone ja esta instalado).
  RASCUNHO IA. Fonte: winget (manifesto verificado pelo SHA256 do pacote). Tamanho do instalador: ~2,2 MB (WinFsp 2.1).
  Uso (PowerShell 7 NAO elevado; o Windows pedira UAC e VOCE deve clicar em Sim):
    pwsh -NoProfile -File .\10-install-winfsp.ps1           # simulacao (padrao)
    pwsh -NoProfile -File .\10-install-winfsp.ps1 -Apply    # instala
  Reversao: winget uninstall --id WinFsp.WinFsp --exact --silent   (desmonte as unidades antes)
  Nao e necessario reiniciar o Windows; reinicie so se o instalador pedir.
#>
param([switch]$Apply)
$ErrorActionPreference = 'Stop'
$id = 'WinFsp.WinFsp'
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if ($isAdmin) { Write-Warning 'Sessao elevada: unidades mapeadas aqui ficam invisiveis ao Explorador. Use PowerShell NAO elevado.' }

$svc = Get-Service WinFsp.Launcher -ErrorAction SilentlyContinue
if ($svc) { "WinFsp ja instalado (WinFsp.Launcher: $($svc.Status)). Nada a fazer."; return }

"[plano] winget install --id $id --exact --source winget --silent --accept-package-agreements --accept-source-agreements"
if (-not $Apply) { "[simulacao] nada foi instalado. Rode com -Apply."; return }

winget install --id $id --exact --source winget --silent --accept-package-agreements --accept-source-agreements
if ($LASTEXITCODE -ne 0) { throw "winget retornou $LASTEXITCODE (UAC recusado ou falha de rede?)" }
Start-Sleep -Seconds 3
Get-Service WinFsp.Launcher | Select-Object Name, Status, StartType | Format-Table -AutoSize
winget list --id $id --exact
"Pronto. Proximo passo: .\20-rclone-remote-pilot.ps1 (simulacao primeiro)."
