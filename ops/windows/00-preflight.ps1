<#
  BioPlatform - pre-voo SOMENTE LEITURA no notebook Windows.
  Uso: pwsh -NoProfile -File .\00-preflight.ps1 [-VpsHost <ip-ou-hostname-da-vps>]
       (exemplo sintetico: -VpsHost 192.0.2.10 ; sem -VpsHost, o teste de rede e pulado)
  Nao instala nada, nao altera configuracao e nao imprime chaves.
  Rascunho IA - revisar antes de executar.
#>
param([string]$VpsHost = '')   # sem valor padrao: informe o IP/hostname da SUA VPS (ver README)
$ErrorActionPreference = 'Continue'
function Sec($t) { "`n## $t" }

Sec 'sistema'
"{0} | PowerShell {1}" -f (Get-CimInstance Win32_OperatingSystem).Caption, $PSVersionTable.PSVersion

Sec 'ferramentas'
foreach ($c in 'ssh', 'scp', 'ssh-keygen', 'git', 'gh', 'winget', 'node', 'pandoc', 'docker', 'rclone') {
  $g = Get-Command $c -ErrorAction SilentlyContinue | Select-Object -First 1
  "{0,-11} {1}" -f $c, $(if ($g) { $g.Source } else { '-' })
}

Sec 'aliases SSH (sem chaves)'
$cfg = Join-Path $env:USERPROFILE '.ssh\config'
if (Test-Path $cfg) {
  Select-String -Path $cfg -Pattern '^\s*(Host|HostName|User|Port)\s' | ForEach-Object { $_.Line.Trim() }
} else { 'sem ~/.ssh/config' }

Sec 'chaves privadas em ~/.ssh (nome e se tem passphrase)'
$keys = Get-ChildItem (Join-Path $env:USERPROFILE '.ssh') -Recurse -File -ErrorAction SilentlyContinue |
  Where-Object { $_.Name -match '^id_(ed25519|rsa|ecdsa)$' }
foreach ($k in $keys) {
  & ssh-keygen.exe -y -P '""' -f $k.FullName 2>&1 | Out-Null
  $st = if ($LASTEXITCODE -eq 0) { 'SEM passphrase' } else { 'com passphrase (ou ilegivel)' }
  "{0,-60} {1}" -f $k.FullName.Replace($env:USERPROFILE, '~'), $st
}
Get-Service ssh-agent -ErrorAction SilentlyContinue | ForEach-Object { "servico ssh-agent: {0} / {1}" -f $_.Status, $_.StartType }

if ($VpsHost) {
  Sec "rede ate a VPS ($VpsHost, porta 22)"
  Test-NetConnection $VpsHost -Port 22 -WarningAction SilentlyContinue |
    ForEach-Object { "TcpTestSucceeded={0}" -f $_.TcpTestSucceeded }
} else {
  Sec 'rede ate a VPS'
  'pulado: informe -VpsHost <ip-ou-hostname> para testar a porta 22'
}

Sec 'WinFsp / SSHFS-Win'
Get-Service WinFsp.Launcher -ErrorAction SilentlyContinue | ForEach-Object { "WinFsp.Launcher: {0}" -f $_.Status }
foreach ($p in 'C:\Program Files (x86)\WinFsp', 'C:\Program Files\SSHFS-Win') { "{0}: {1}" -f $p, (Test-Path $p) }

Sec 'letras de unidade (V:, W:, X:) e conexoes atuais'
foreach ($l in 'V', 'W', 'X') {
  $used = (Get-PSDrive -PSProvider FileSystem -ErrorAction SilentlyContinue | Where-Object { $_.Name -eq $l }) -ne $null
  "{0}: {1}" -f $l, $(if ($used) { 'EM USO' } else { 'livre' })
}
net use 2>&1 | Select-Object -First 12

"`n## fim do pre-voo (somente leitura)"
