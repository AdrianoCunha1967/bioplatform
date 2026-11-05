<#
.SYNOPSIS
  BioPlatform A-19 e A-08 (lado notebook): edita aliases do ~/.ssh/config com seguranca (chave nova e/ou IP da Tailscale).
  RASCUNHO IA. Edita blocos 'Host' JA existentes (nao cria alias novo: para isso use o 20). Simulacao por padrao; -Apply grava (com backup datado do ~/.ssh/config).
.DESCRIPTION
  Para cada alias informado, no bloco "Host <alias>" do ssh config:
    -PubKeyFile  : troca IdentityFile e IdentitiesOnly por  IdentityFile "<.pub>"  e  IdentitiesOnly yes (caminho entre aspas)
                   (o ssh oferece ao agente do 1Password SOMENTE a chave desse .pub; a privada nunca sai do cofre);
    -HostName    : troca o HostName (ex.: IP da Tailscale, sintetico 100.64.0.10);
    -HostKeyAlias: fixa o nome usado no known_hosts (ex.: o IP publico, para reaproveitar a host key ja confiavel).
  Nao toca blocos de outros aliases nem as linhas Include; preserva o tipo de quebra de linha; recusa arquivo com PRIVATE KEY.
  Com -Apply, ANTES de gravar valida o arquivo novo com "ssh -G -F <temporario> <alias>" (aborta sem gravar se falhar);
  depois de gravar, confere com "ssh -G <alias>" e avisa se o resultado nao bater.
.EXAMPLE
  # A-19: chave nova para root e biodev
  pwsh -NoProfile -File .\40-ssh-alias-edit.ps1 -Alias vps-exemplo-a,vps-exemplo-b -PubKeyFile $HOME\.ssh\minha-chave-1p.pub [-Apply]
  # A-08: migrar para a Tailscale mantendo a confianca na host key publica
  pwsh -NoProfile -File .\40-ssh-alias-edit.ps1 -Alias vps-exemplo-a,vps-exemplo-b,vps-exemplo-c -HostName 100.64.0.10 -HostKeyAlias 192.0.2.10 [-Apply]
  # (aliases e IPs acima sao SINTETICOS; o alias precisa JA existir como bloco 'Host' no ssh config - o 20 cria o seu)
.NOTES
  Reversao: copie o backup ~/.ssh/config.bak-AAAAMMDD-HHMMSS de volta para ~/.ssh/config.
  Teste: -ConfigPath <copia> opera numa copia do arquivo.
#>
[CmdletBinding()]
param(
  [Parameter(Mandatory)][string[]]$Alias,
  [string]$PubKeyFile,
  [string]$HostName,
  [string]$HostKeyAlias,
  [string]$ConfigPath = (Join-Path $HOME '.ssh\config'),
  [switch]$Apply
)
$ErrorActionPreference = 'Stop'
# "pwsh -File" entrega "a,b" como UMA string: separa por virgula para aceitar as duas formas
$Alias = @($Alias | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
if (-not $PubKeyFile -and -not $HostName -and -not $HostKeyAlias) { throw 'Informe -PubKeyFile e/ou -HostName (e/ou -HostKeyAlias).' }
if ($HostKeyAlias -and -not $HostName -and -not $PubKeyFile) { Write-Warning 'Somente -HostKeyAlias informado.' }
if ($HostName -and -not $HostKeyAlias) {
  Write-Warning 'Sem -HostKeyAlias: o known_hosts nao tem a host key do novo HostName e o ssh vai perguntar (StrictHostKeyChecking). Informe o IP publico para reaproveitar a confianca.'
}
$pubFwd = $null; $pubLeaf = $null
if ($PubKeyFile) {
  if (-not (Test-Path -LiteralPath $PubKeyFile)) { throw "Arquivo .pub nao encontrado: $PubKeyFile" }
  if ((Get-Content -LiteralPath $PubKeyFile -Raw) -match 'PRIVATE KEY') { throw 'RECUSADO: o arquivo contem PRIVATE KEY (informe so a chave publica)' }
  $pubFull = (Resolve-Path -LiteralPath $PubKeyFile).Path
  $pubFwd = $pubFull -replace '\\', '/'
  $pubLeaf = Split-Path -Leaf $pubFull
}
if (-not (Test-Path -LiteralPath $ConfigPath)) { throw "ssh config nao encontrado: $ConfigPath" }

$raw = [IO.File]::ReadAllText($ConfigPath)
$nl = if ($raw -match "`r`n") { "`r`n" } else { "`n" }
$lines = $raw -split "`r?`n"
$drop = @(); $ins = @()
if ($pubFwd)       { $drop += 'IdentityFile', 'IdentitiesOnly' }
if ($HostName)     { $drop += 'HostName' }
if ($HostKeyAlias) { $drop += 'HostKeyAlias' }
$dropRx = '^\s*(' + ($drop -join '|') + ')\s'

$out = New-Object System.Collections.Generic.List[string]
$done = @{}
$inBlock = $false; $indent = '    '
for ($i = 0; $i -lt $lines.Count; $i++) {
  $l = $lines[$i]
  if ($l -match '^\s*(Host|Match)\s') {
    $inBlock = $false
    if ($l -match '^\s*Host\s+(.+?)\s*$') {
      $tokens = $Matches[1] -split '\s+'
      $hit = @($tokens | Where-Object { $Alias -contains $_ })
      if ($hit.Count -gt 0) {
        $inBlock = $true; $done[$hit[0]] = $true
        if ($tokens.Count -gt 1) { Write-Warning "O bloco '$($tokens -join ' ')' lista varios aliases; a mudanca vale para todos." }
        $out.Add($l)
        for ($j = $i + 1; $j -lt $lines.Count; $j++) {
          if ($lines[$j] -match '^\s*(Host|Match)\s') { break }
          if ($lines[$j] -match '^(\s+)\S') { $indent = $Matches[1]; break }
        }
        if ($HostName)     { $out.Add("${indent}HostName $HostName") }
        if ($HostKeyAlias) { $out.Add("${indent}HostKeyAlias $HostKeyAlias") }
        if ($pubFwd)       { $out.Add("${indent}IdentityFile `"$pubFwd`""); $out.Add("${indent}IdentitiesOnly yes") }  # aspas: caminho com espaco
        continue
      }
    }
  }
  if ($inBlock -and $l -match $dropRx) { continue }  # remove os antigos do bloco
  $out.Add($l)
}
$missing = @($Alias | Where-Object { -not $done.ContainsKey($_) })
if ($missing.Count -gt 0) { throw "Alias sem bloco 'Host' no arquivo: $($missing -join ', ')" }
$newRaw = ($out -join $nl)

Write-Host "== ssh config: $ConfigPath"
Write-Host "== aliases: $($Alias -join ', ')"
$cmp = Compare-Object -ReferenceObject ($raw -split "`r?`n") -DifferenceObject ($newRaw -split "`r?`n")
if (-not $cmp) { Write-Host 'Nada a mudar.'; return }
$cmp | ForEach-Object { '{0} {1}' -f $(if ($_.SideIndicator -eq '=>') { '+' } else { '-' }), $_.InputObject } | Write-Host

if (-not $Apply) { Write-Host "`n[simulacao] nada foi gravado. Rode com -Apply apos revisar."; return }

# Valida o arquivo NOVO com "ssh -G -F <temporario> <alias>" ANTES de sobrescrever o real: uma linha invalida
# derruba o ssh config inteiro (todos os aliases). Temporario ao lado do config, removido no finally.
$tmp = "$ConfigPath.validar-$PID"
try {
  [IO.File]::WriteAllText($tmp, $newRaw, (New-Object Text.UTF8Encoding($false)))
  foreach ($a in $Alias) {
    $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $res = & ssh.exe -G -F $tmp $a 2>&1
    $rc = $LASTEXITCODE
    $ErrorActionPreference = $eap
    if ($rc -ne 0) {
      $msg = ($res | Where-Object { $_ -is [System.Management.Automation.ErrorRecord] } | ForEach-Object { $_.ToString() }) -join ' | '
      throw "ssh -G recusou o config novo para '$a' (exit $rc): $msg. Nada foi gravado."
    }
  }
} finally {
  Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
}
Write-Host 'Validado com ssh -G -F (config novo, antes de gravar).'

$bk = "$ConfigPath.bak-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
Copy-Item -LiteralPath $ConfigPath -Destination $bk
[IO.File]::WriteAllText($ConfigPath, $newRaw, (New-Object Text.UTF8Encoding($false)))
Write-Host "`nGravado. Backup: $bk"
if ($ConfigPath -eq (Join-Path $HOME '.ssh\config')) {
  foreach ($a in $Alias) {
    $g = & ssh.exe -G $a 2>$null
    $ok = $true; $show = @()
    if ($pubFwd)       { $idf = ($g | Where-Object { $_ -match '^identityfile ' }) -join '; '; $only = ($g | Where-Object { $_ -match '^identitiesonly ' }) -join ''
                         $show += $idf, $only; if (-not (($idf -like "*$pubLeaf*") -and ($only -eq 'identitiesonly yes'))) { $ok = $false } }
    if ($HostName)     { $hn = ($g | Where-Object { $_ -match '^hostname ' }) -join ''; $show += $hn; if ($hn -ne "hostname $HostName") { $ok = $false } }
    if ($HostKeyAlias) { $ka = ($g | Where-Object { $_ -match '^hostkeyalias ' }) -join ''; $show += $ka; if ($ka -ne "hostkeyalias $HostKeyAlias") { $ok = $false } }
    Write-Host ("  {0}: {1}  ->  {2}" -f $a, ($show -join '; '), $(if ($ok) { 'OK' } else { 'CONFERIR' }))
  }
}
Write-Host 'Proximo passo: teste cada alias em SESSAO NOVA (o 1Password pede autorizacao) antes de remover a chave antiga ou fechar a porta 22 publica.'
