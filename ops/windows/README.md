# ops/windows - backups da VPS como unidade somente leitura no Windows

> **Rascunho IA.** Nada aqui foi revisado pelo RT (Adriano). Marcadores: [V] verificado na preparacao deste pacote; [I] informado pelo comandante e repassado; [H] hipotese; [N/T] nao testado.
> Todos os valores de IP, usuario, alias e chave nos exemplos sao **sinteticos**. Troque pelos da sua VPS e da sua conta.

## Decisao recomendada

Adotar a rota **00 preflight -> 10 WinFsp -> (etapa administrativa humana na VPS) -> 20 remote + piloto -> 31 montagem no logon**. O 30 (tarefa agendada) fica como alternativa documentada; o 40 so serve para migrar aliases SSH que ja existem. Cada pessoa usa a **propria** chave no **proprio** 1Password e a **propria** conta Linux.

## Finalidade

Montar, **somente leitura**, a pasta de backups da VPS (`/srv/backups/biolaw-platform` [I]) como unidade (padrao `X:`) no Windows, usando rclone (SFTP) sobre Tailscale, com o agente SSH do 1Password. **Nenhum segredo fica em disco**: a chave privada nunca sai do cofre; os scripts so aceitam o arquivo `.pub` e recusam arquivo com `PRIVATE KEY`.

## Pre-requisitos

| Item | Detalhe |
|---|---|
| PowerShell 7 (`pwsh`) | **Obrigatorio.** O 20 usa `-Encoding utf8NoBOM` (inexistente no Windows PowerShell 5.1: falha ao executar, nao ao parsear) e o 31 chama `pwsh` do PATH. |
| 1Password | Desktop com **agente SSH ativo** (pipe `//./pipe/openssh-ssh-agent`) e a sua chave SSH cadastrada; exporte so a chave **publica** (`.pub`) para `~/.ssh`. |
| Tailscale | Ativo no notebook e na mesma tailnet da VPS (`srv2094389`). |
| OpenSSH cliente | `C:\Windows\System32\OpenSSH\ssh.exe` (o remote do rclone aponta para ele). |
| rclone | Instalado e no PATH (o 31 e o 30 resolvem o executavel real quando o PATH tem link simbolico do WinGet). |
| WinFsp | Instalado pelo 10. |
| Conta Linux na VPS | **Etapa administrativa humana**, abaixo. |

### Etapa administrativa humana (fora deste pacote)

O 20 depende de `vps\10-provision-access.sh`, que **nao esta neste pacote**. Esse script cria a conta Linux de cada pessoa na VPS e instala nela a chave **PUBLICA**. E uma **etapa administrativa, humana**, executada por quem tem usuario e privilegio na VPS (hoje, o administrador), e precisa acontecer **antes** do 20 `-Apply`. Sem ela, o teste `ssh ... 'id -un'` do 20 falha. Esta etapa nao foi revisada aqui [N/T].

### Onde achar os valores (nao ha valor padrao real nos scripts)

| Valor | Onde achar |
|---|---|
| IP da Tailscale da VPS (`-TailscaleIp`) | No notebook: `tailscale status` ou `tailscale ip -4 srv2094389` (ou o nome da maquina na sua tailnet). |
| IP publico da VPS (`-PublicIp`, usado como `HostKeyAlias`) | hPanel da hospedagem, ou o DNS do hostname da VPS (`nslookup <hostname>`). Serve para reaproveitar a host key ja confiavel no `known_hosts`. |
| Usuario Linux (`-User`) | O que o administrador criou para voce na etapa acima. |
| `.pub` (`-PubKeyFile`) | Chave publica exportada do **seu** 1Password. |

## Ordem de uso

0. Abra **PowerShell 7 NAO elevado** (unidades mapeadas em sessao elevada ficam invisiveis ao Explorador).
1. `00-preflight.ps1` (somente leitura).
2. `10-install-winfsp.ps1` (simulacao; depois `-Apply`, com UAC).
3. **Etapa administrativa humana** na VPS (acima).
4. `20-rclone-remote-pilot.ps1` (simulacao; depois `-Apply`; depois o piloto manual do passo [4] que o script imprime).
5. `31-startup-mount.ps1 -Install` (montagem no logon). Alternativa: `30`.
6. Rollback: `90-rollback.ps1`, mais `31 -Uninstall` quando o 31 foi usado.

> **Divergencia com a ordem informada ao empacotador (00 -> 10 -> 40 -> 20 -> 31).** Pela leitura do codigo [V]: o bloco [1] do 20 **cria** o `Host <alias>` no `~/.ssh/config`, e o 40 apenas **edita** blocos `Host` que ja existem (lanca "Alias sem bloco 'Host'" se faltar). Logo, para quem comeca do zero, o 40 **nao** vem antes do 20; ele e opcional, para migrar aliases antigos (trocar a chave ou mover o `HostName` para a Tailscale). Segui o codigo.

## Scripts

Todos os `.ps1` sao **ASCII puro, sem BOM, fim de linha CRLF** [V]; funcionam em qualquer codificacao ANSI/UTF-8.

### 00-preflight.ps1

| | |
|---|---|
| **O que faz** | Pre-voo **somente leitura**: sistema e versao do PowerShell; ferramentas no PATH (ssh, git, rclone, winget...); linhas `Host/HostName/User/Port` do `~/.ssh/config`; nomes das chaves privadas em `~/.ssh` e se tem passphrase (testa com `ssh-keygen -y`, sem imprimir a chave); servico `ssh-agent`; porta 22 da VPS (somente se `-VpsHost` for informado); WinFsp/SSHFS-Win; letras V:, W:, X: livres. |
| **Como usar** | `pwsh -NoProfile -File .\00-preflight.ps1 -VpsHost 192.0.2.10` (sintetico; sem `-VpsHost` o teste de rede e pulado). A saida mostra `HostName` do seu ssh config: trate como interna, nao cole em canal publico. |
| **Como reverter** | Nada a reverter (nao altera nada). |

### 10-install-winfsp.ps1

| | |
|---|---|
| **O que faz** | Instala o WinFsp (unico pre-requisito do `rclone mount`) via `winget` (`WinFsp.WinFsp`). Se o servico `WinFsp.Launcher` ja existe, nao faz nada. Aviso se a sessao estiver elevada. |
| **Como usar** | `pwsh -NoProfile -File .\10-install-winfsp.ps1` (simulacao) e `... -Apply` (instala; o Windows pede UAC e voce clica em Sim). Nao exige reiniciar, salvo se o instalador pedir. |
| **Como reverter** | `winget uninstall --id WinFsp.WinFsp --exact --silent` (desmonte as unidades antes) ou `90-rollback.ps1 -UninstallWinFsp -Apply`. |

### 20-rclone-remote-pilot.ps1

| | |
|---|---|
| **O que faz** | (1) Insere o bloco `Host <alias>` no `~/.ssh/config` (antes do primeiro `Host/Match`, depois dos `Include`; faz backup `config.bak-AAAAMMDD-HHMM`), com `IdentityAgent //./pipe/openssh-ssh-agent`, `IdentityFile "<.pub>"` (entre aspas: um caminho com espaco sem aspas invalida o `~/.ssh/config` inteiro), `IdentitiesOnly yes`, `HostKeyAlias <ip publico>` e `StrictHostKeyChecking yes`. (2) Confere se ha entrada no `known_hosts` para o IP publico (so avisa; confira o fingerprint no console da hospedagem antes de aceitar). (3) Cria o remote rclone (`sftp`, usando o `ssh.exe` do Windows, sem segredo) em `%APPDATA%\rclone\rclone.conf` e **recusa** se esse arquivo ja existir. (4) Testa `ssh -o BatchMode=yes <alias> 'id -un'` e `rclone lsd <remote>:/srv`. (5) Imprime o comando do piloto de montagem (X:, `--read-only`) para rodar em **outra janela**. |
| **Como usar** | `pwsh -NoProfile -File .\20-rclone-remote-pilot.ps1 -User <usuario> -TailscaleIp 100.64.0.10 -PublicIp 192.0.2.10 -PubKeyFile "$env:USERPROFILE\.ssh\<chave-1password>.pub"` (simulacao) e o mesmo com `-Apply`. Opcionais: `-Alias` (padrao `biolaw-vps-<usuario>`), `-Remote` (padrao `biolaw-vps`). `-TailscaleIp` e `-PublicIp` sao obrigatorios e **nao tem padrao**. 1Password desbloqueado; ele pode pedir autorizacao. |
| **Como reverter** | `90-rollback.ps1 -RemoveRemote -RestoreSshConfig "<caminho do config.bak-...>" -Apply`. Limitacao: se `rclone.conf` ja existia, o script para depois de gravar o alias; adicione o remote manualmente e revise. |

### 31-startup-mount.ps1 (rota recomendada de montagem)

| | |
|---|---|
| **O que faz** | Monta `X:` (somente leitura) a cada logon pela pasta **Inicializar** do Windows. Mecanismo, conforme o codigo [V]: grava um **lancador** `%LOCALAPPDATA%\rclone\montar-<letra>.ps1` e um **atalho** `Biolaw VPS montar <letra>.lnk` na pasta Inicializar. O atalho executa `pwsh -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File <lancador>`. O lancador espera 30 s (rede e 1Password), sai se a unidade ja existe, resolve o `rclone.exe` real (se o do PATH for link simbolico do WinGet, usa o alvo; sobrevive a `winget upgrade`) e inicia `rclone mount <remote>:<caminho> X: --network-mode --volname ... --read-only --dir-cache-time 30s --log-level INFO --log-file %LOCALAPPDATA%\rclone\mount-X.log` em janela oculta. A linha de comando vai ao `Start-Process` como **uma unica string**, com cada valor entre aspas duplas (caminho com espaco ou apostrofo nao quebra o lancador). O `-Install` ainda remove a tarefa agendada antiga de mesmo nome (do 30), monta agora (`-Delay 0`), espera ate 20 s a unidade aparecer e tenta gravar `X:\.teste-escrita` (deve **falhar**; se gravar, emite aviso). |
| **Como usar** | `pwsh -NoProfile -File .\31-startup-mount.ps1 -Install`. Opcionais: `-Letter X`, `-RemotePath 'biolaw-vps:/srv/backups/biolaw-platform'`, `-VolName '\\biolaw-vps\backups'`. **Nao ha modo simulacao**: `-Install` age de imediato. Depende do alias criado pelo 20 e do remote `biolaw-vps`. |
| **Como reverter** | `pwsh -NoProfile -File .\31-startup-mount.ps1 -Uninstall` (remove atalho, lancador e encerra o `rclone` cuja linha de comando contem ` X: `). O `90-rollback.ps1` **nao** remove o atalho/lancador do 31. |

### 30-register-mount-tasks.ps1 (alternativa)

| | |
|---|---|
| **O que faz** | Registra **uma tarefa agendada por unidade** (`Biolaw VPS montar <letra>`): gatilho no logon com atraso de 30 s, usuario atual, `RunLevel Limited`, sem limite de tempo, roda na bateria, so com rede, sem duplicar, 3 repeticoes a cada 1 min. Com `-Apply` inicia a tarefa, espera 25 s e mostra `LastTaskResult` (0 ou 267009 = ok). |
| **Como usar** | `pwsh -NoProfile -File .\30-register-mount-tasks.ps1 -Letter X -RemotePath 'biolaw-vps:/srv/backups/biolaw-platform' -VolName '\\biolaw-vps\backups' -Apply` (sem `-Apply`, so mostra o plano). **Somente leitura por padrao**: o script sempre coloca `--read-only`. Montagem gravavel so com o switch explicito `-Writable` (emite aviso; nao recomendado para backups). `-ReadOnly` continua aceito por compatibilidade e nao muda nada; `-Writable` junto com `-ReadOnly` e recusado. Feche o piloto do 20 antes (a letra nao pode estar em uso). |
| **Como reverter** | `90-rollback.ps1 -RemoveTasks -Apply`. |

### 40-ssh-alias-edit.ps1 (opcional)

| | |
|---|---|
| **O que faz** | Edita, sem tocar nos outros blocos nem nos `Include`, aliases `Host` **ja existentes** do `~/.ssh/config`: troca `IdentityFile`/`IdentitiesOnly` por um novo `.pub` (caminho entre aspas), e/ou o `HostName`, e/ou fixa `HostKeyAlias`. Mostra o diff; com `-Apply`, valida o arquivo novo com `ssh -G -F <temporario> <alias>` **antes** de gravar (aborta sem gravar se falhar), grava backup datado e confere com `ssh -G`. Recusa arquivo com `PRIVATE KEY`. |
| **Como usar** | Trocar chave: `pwsh -NoProfile -File .\40-ssh-alias-edit.ps1 -Alias vps-exemplo-a,vps-exemplo-b -PubKeyFile $HOME\.ssh\minha-chave-1p.pub [-Apply]`. Migrar para a Tailscale mantendo a confianca na host key: `... -Alias vps-exemplo-a -HostName 100.64.0.10 -HostKeyAlias 192.0.2.10 [-Apply]`. `-ConfigPath <copia>` opera numa copia para teste. Teste cada alias em **sessao nova** antes de remover chave antiga ou fechar a porta 22 publica. |
| **Como reverter** | Copie `~/.ssh/config.bak-AAAAMMDD-HHMMSS` de volta para `~/.ssh/config` (ou `90-rollback.ps1 -RestoreSshConfig "<bak>" -Apply`). |

### 90-rollback.ps1

| | |
|---|---|
| **O que faz** | Reversao em simulacao por padrao. Sempre inclui desmontar (`Stop-Process -Name rclone`, que encerra **todos** os `rclone` do usuario, nao so o da montagem). Opcoes: `-RemoveTasks` (tarefas do 30), `-RemoveRemote` (`rclone config delete biolaw-vps`), `-RestoreSshConfig "<bak>"`, `-UninstallWinFsp`. |
| **Como usar** | `pwsh -NoProfile -File .\90-rollback.ps1 -RemoveTasks -RemoveRemote -RestoreSshConfig "<caminho do .bak>" [-UninstallWinFsp] -Apply`. Verificacao: `net use`, `Get-ScheduledTask -TaskName 'Biolaw VPS montar*'`, `Get-Service WinFsp.Launcher`. |
| **Como reverter** | N/A. **Lacuna:** nao remove o atalho/lancador do 31 (use `31 -Uninstall`) nem os logs em `%LOCALAPPDATA%\rclone`. |

## Por que o 31 substituiu o 30

O comandante relatou [I] que o Agendador de Tarefas do Windows devolveu `LastTaskResult 1` quando a tarefa do 30 foi disparada a partir de uma sessao do Claude Code; o proprio cabecalho do 31 registra que isso ocorreu ate para `cmd /c whoami` iniciado por `Start-ScheduledTask`, **sem log** [I]. A causa nao foi determinada [H: contexto de sessao/logon da tarefa, que nao tem acesso ao pipe do agente SSH do 1Password nem a sessao interativa onde o WinFsp funciona; o 31 parte dessa premissa]. O 31 evita o Agendador: a **pasta Inicializar roda na sessao interativa do usuario**, onde o 1Password e o WinFsp funcionam (mecanismo descrito acima, a partir do codigo). Ressalvas:

- O 31 nao tem a repeticao automatica do 30 (`RestartCount 3`). Se o 1Password ainda estiver bloqueado 30 s apos o logon, a montagem falha em silencio; desbloqueie e rode `31 -Install` de novo (ou confira `%LOCALAPPDATA%\rclone\mount-X.log`).
- O 30 pode funcionar em outra maquina ou fora de uma sessao do Claude Code [N/T]; por isso ficou como alternativa.

## Adocao por outro usuario (Adriano, Fernando)

Credencial nao se compartilha por script. Cada pessoa:

1. Tem a **propria** chave SSH no **proprio** 1Password, com o agente SSH ativo, e exporta somente a `.pub` para `~/.ssh`. Nunca use nem copie a chave de outra pessoa.
2. Entra na tailnet com a propria conta e confirma que enxerga a VPS (`tailscale status`).
3. Pede ao administrador a etapa administrativa humana: **conta Linux propria**, com a sua `.pub`, via `vps\10-provision-access.sh` (fora deste pacote), com leitura em `/srv/backups/biolaw-platform` [I]. Pergunte tambem o IP publico e o da Tailscale, se nao os achar pelas dicas acima.
4. Instala PowerShell 7 e rclone (`winget`), abre pwsh nao elevado e roda 00 -> 10 -> 20 (simulacao, depois `-Apply`, com `-User` = a **sua** conta) -> piloto manual -> 31 `-Install`.
5. Confirma que a escrita em `X:` e negada e registra o resultado (quem validou, data, versao do Windows/rclone/WinFsp).
6. Para sair: `31 -Uninstall` e `90-rollback.ps1 ... -Apply`.

O RT aprova o uso, se a politica interna exigir; este pacote e **Rascunho IA** e nao substitui essa revisao.

## Status de teste

| Item | Status |
|---|---|
| Versoes **originais** dos scripts | Usadas pelo comandante [I], com valores e conta dele. |
| Versoes **parametrizadas** deste pacote | Passaram pelo **parser** do pwsh 7 e do Windows PowerShell 5.1 [V] (so sintaxe). Comportamento: **[N/T]**. |
| Execucao em PS 5.1 | O parse em 5.1 **nao** prova execucao: o 20 exige pwsh 7 (`utf8NoBOM`). |
| `00` sem `-VpsHost`, `20` com `-Alias` derivado | Logica nova (pequena) feita na parametrizacao: **[N/T]**. |
| Etapa de provisionamento na VPS | Fora do pacote: **[N/T]**. |
| Correcoes da auditoria (05/11): aspas no `IdentityFile` (20 e 40) e validacao `ssh -G -F` antes de gravar (40) | [V] em copias sinteticas de config, com OpenSSH_for_Windows 9.5p2: caminho com espaco aceito; config com outra linha invalida aborta sem gravar; o 20 so em simulacao. |
| Correcao da auditoria: `--read-only` incondicional no 30, `-Writable` explicito | [V] em simulacao (sem `-Apply`); registro da tarefa **[N/T]**. |
| Correcao da auditoria: linha de comando do lancador do 31 em uma unica string com aspas | [V] argv conferido com processo-espiao (Node) para perfil com espaco e apostrofo; leitura pelo `rclone` **[H]** (mesma convencao de linha de comando do Windows); `-Install` **[N/T]**. |

## Parametrizacao aplicada (resumo)

Removidos dos scripts: IP publico e IP da Tailscale (agora parametros obrigatorios no 20; `-VpsHost` opcional no 00), usuario Linux, alias nominal, nome da chave e aliases dos exemplos do 40 (trocados por valores sinteticos: `192.0.2.10` da faixa de documentacao RFC 5737; `100.64.0.10` como placeholder da Tailscale). Os caminhos usam `$env:USERPROFILE`/`$HOME`. O alias padrao do 20 passou de um nome fixo para `biolaw-vps-<usuario>`.
