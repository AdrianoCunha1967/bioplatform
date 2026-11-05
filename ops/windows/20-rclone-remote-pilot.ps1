<#
  BioPlatform - alias SSH + remote rclone + piloto de montagem SOMENTE LEITURA (via Tailscale e agente SSH do 1Password).
  RASCUNHO IA. Valide em simulacao antes de -Apply. Reversao: .\90-rollback.ps1
  Pre-requisitos: WinFsp instalado (10-install-winfsp.ps1); conta Linux criada na VPS com a chave PUBLICA do 1Password
  (vps\10-provision-access.sh); Tailscale ativo no notebook; 1Password desbloqueado.
  Uso:
    pwsh -NoProfile -File .\20-rclone-remote-pilot.ps1 -User <usuario> -TailscaleIp 100.64.0.10 -PublicIp 192.0.2.10 -PubKeyFile "$env:USERPROFILE\.ssh\<chave-1password>.pub"           # simulacao
    pwsh -NoProfile -File .\20-rclone-remote-pilot.ps1 -User <usuario> -TailscaleIp 100.64.0.10 -PublicIp 192.0.2.10 -PubKeyFile "...\<chave>.pub" -Apply
  (100.64.0.10 e 192.0.2.10 sao valores SINTETICOS; use os da sua VPS - ver README.)
  Alias SSH padrao: biolaw-vps-<usuario> (mude com -Alias).
  Nada aqui guarda segredo: o rclone usa o ssh.exe do Windows e o agente do 1Password.
#>
param(
  [Parameter(Mandatory)][string]$User,
  [Parameter(Mandatory)][string]$PubKeyFile,
  [Parameter(Mandatory)][string]$TailscaleIp,   # IP da VPS na tailnet: 'tailscale ip -4 srv2094389' ou 'tailscale status'
  [Parameter(Mandatory)][string]$PublicIp,      # IP publico da VPS; usado como HostKeyAlias: reaproveita a host key ja confiavel
  [string]$Alias       = '',                    # vazio = biolaw-vps-<usuario>
  [string]$Remote      = 'biolaw-vps',
  [switch]$Apply
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if (-not $Alias) { $Alias = "biolaw-vps-$User" }
if (-not (Test-Path $PubKeyFile)) { throw "chave publica nao encontrada: $PubKeyFile" }
if ((Get-Content $PubKeyFile -Raw) -match 'PRIVATE KEY') { throw 'ESTE ARQUIVO PARECE CHAVE PRIVADA: aborte.' }

$cfg  = Join-Path $env:USERPROFILE '.ssh\config'
$conf = Join-Path $env:APPDATA 'rclone\rclone.conf'
$block = @"
Host $Alias
    HostName $TailscaleIp
    User $User
    IdentityAgent //./pipe/openssh-ssh-agent
    IdentityFile "$($PubKeyFile -replace '\\','/')"
    IdentitiesOnly yes
    HostKeyAlias $PublicIp
    StrictHostKeyChecking yes
    ServerAliveInterval 30
    ServerAliveCountMax 3

"@
"[1] alias SSH '$Alias' em $cfg (inserido ANTES do primeiro Host/Match e DEPOIS das linhas Include, para nao mudar o escopo do Include)"
$already = (Test-Path $cfg) -and ((Get-Content $cfg -Raw) -match "(?m)^\s*Host\s+$([regex]::Escape($Alias))\s*$")
if ($already) { "    ja existe; nada a fazer" } else { $block -split "`n" | ForEach-Object { "    $_" } }

"[2] known_hosts: precisa existir entrada para $PublicIp (fingerprint ja confiavel)"
$kh = & ssh-keygen.exe -F $PublicIp 2>$null
if ($kh) { "    ok: entrada encontrada" } else { "    ATENCAO: sem entrada para $PublicIp. Confira o fingerprint no Terminal do hPanel (ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub) antes de aceitar." }

"[3] remote rclone '$Remote' em $conf (sem segredos; usa o ssh.exe do Windows)"
"    [$Remote]"; "    type = sftp"; "    ssh = C:\Windows\System32\OpenSSH\ssh.exe -o BatchMode=yes $Alias"; "    disable_hashcheck = true"

"[4] piloto (rode em OUTRA janela do PowerShell, em primeiro plano; Ctrl+C desmonta):"
"    rclone mount `"${Remote}:/srv/backups/biolaw-platform`" X: --read-only --network-mode --volname `"\\$Remote\backups`" --vfs-cache-mode writes --dir-cache-time 30s --log-level INFO --log-file `"$env:LOCALAPPDATA\rclone\mount-X.log`""

if (-not $Apply) { "[simulacao] nada foi alterado. Rode com -Apply para executar [1] e [3] e testar a listagem."; return }

New-Item -ItemType Directory -Force (Split-Path $cfg) | Out-Null
if (Test-Path $cfg) { Copy-Item $cfg "$cfg.bak-$(Get-Date -Format yyyyMMdd-HHmm)" }
if (-not $already) {
  $lines = if (Test-Path $cfg) { @(Get-Content $cfg) } else { @() }
  $first = $lines | Select-String -Pattern '^\s*(Host|Match)\s' | Select-Object -First 1
  $blockLines = @($block -split "`r?`n")
  if ($first) {
    $idx  = $first.LineNumber            # 1-based
    $head = if ($idx -gt 1) { $lines[0..($idx - 2)] } else { @() }
    $new  = @($head) + $blockLines + @($lines[($idx - 1)..($lines.Count - 1)])
  } else {
    $new = @($lines) + $blockLines
  }
  Set-Content -Path $cfg -Encoding utf8NoBOM -Value $new
  "    alias gravado (backup em $cfg.bak-*)"
}
"    teste sem prompts: ssh -o BatchMode=yes $Alias 'id -un'  (o 1Password pode pedir autorizacao uma vez)"
$who = & ssh.exe -o BatchMode=yes $Alias 'id -un' 2>&1
"    resposta: $who"
if ($who -ne $User) { throw "o login nao retornou '$User'. Confira a chave publica instalada na VPS e a Tailscale." }

New-Item -ItemType Directory -Force (Split-Path $conf) | Out-Null
if (Test-Path $conf) { throw "$conf ja existe: revise manualmente antes de continuar" }
Set-Content -Path $conf -Encoding utf8NoBOM -Value @("[$Remote]", 'type = sftp', "ssh = C:\Windows\System32\OpenSSH\ssh.exe -o BatchMode=yes $Alias", 'disable_hashcheck = true')
New-Item -ItemType Directory -Force "$env:LOCALAPPDATA\rclone" | Out-Null
"    listagem somente leitura:"
rclone lsd "${Remote}:/srv" -vv 2>&1 | Select-Object -First 15
"Pronto. Rode o piloto do passo [4] em outra janela e confira X: no Explorador (gravacao deve FALHAR: somente leitura)."
