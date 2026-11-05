# hostinger-gate: trava PreToolUse para o conector Hostinger (Claude Code)

> **Rascunho IA.** Pacote preparado para revisão humana (RT e dono do pacote) antes de PR e adoção. Nada aqui foi instalado em `settings.json` de ninguém. Marcadores: [V] verificado na preparação deste pacote; [I] informado, não reverificado; [H] hipótese; [N/T] não testado.

## Finalidade

O Claude Code chama o conector Hostinger por duas ferramentas genéricas, `execute` e `multi-execute`, que recebem o nome da operação em `tool_input`. Um único nome de ferramenta cobre leitura e escrita (criar snapshot, reiniciar VM, mudar firewall). O gate é um hook `PreToolUse` que olha a operação e só deixa passar as de **leitura** que estão numa allowlist explícita (`ALLOW`, em `hostinger-gate.mjs`). Qualquer outra operação é bloqueada (exit 2), salvo exceção de uso único válida (ver abaixo).

Efeito prático: **o gate só bloqueia; ele não autoriza nada.** Para operações da allowlist ele sai com 0, que na documentação do Claude Code significa "sem decisão": o fluxo normal de permissão continua valendo (regras `ask`, modo de permissão) [V-doc]. Com a regra `ask` obrigatória (seção "Instalação"), **cada leitura continua pedindo confirmação**. Não use `permissionDecision: "allow"` no hook nem amplie regras `allow` para tirar esse atrito: uma regra `ask` correspondente continua pedindo confirmação mesmo quando o hook devolve `"allow"` [V-doc], e remover a regra deixaria o gate como única barreira.

Limitação real: a exceção de uso único é um arquivo JSON comum. O gate confere prazo (teto de 2 h) e o **formato** do ID de aprovação, mas não a integridade do arquivo nem se a aprovação existe. Qualquer processo com escrita na pasta do hook, inclusive o próprio agente, pode criar uma exceção aceita ou editar o gate (limite "h"). A barreira contra escrita sem humano é a regra `ask`, não o arquivo de exceção.

Allowlist atual [V] (14 operações, lidas do arquivo): `vps_virtual-machines_list`, `vps_virtual-machines_get`, `vps_virtual-machines_metrics`, `vps_firewall_list`, `vps_firewall_get`, `vps_backups_list`, `vps_snapshots_get`, `vps_ssh-keys_list-virtual-machine`, `vps_actions_list`, `vps_docker_list`, `vps_monarx_scan-metrics`, `vps_data-centers_list`, `vps_templates_list`, `billing_subscriptions_list`. Que todas sejam de fato somente leitura na API da Hostinger é [H], com base apenas nos nomes; revise na PR.

## Arquivos

| Arquivo | Função |
|---|---|
| `hostinger-gate.mjs` | O hook. Lê o evento JSON do stdin até EOF; sai com 0 (sem objeção; segue o fluxo normal de permissão) ou 2 (bloqueia). |
| `test-hostinger-gate.mjs` | Teste em Node puro, sem dependências. Roda numa cópia temporária do gate. |
| `README.md` | Este arquivo. |

Arquivos criados em tempo de uso, **ao lado do script instalado**: `hostinger-gate.log` e, quando houver exceção, `hostinger-gate.allow-once.json`. Não versione nenhum dos dois (inclua ambos no `.gitignore` se o script ficar dentro de um repositório).

## Requisitos

- Node.js no PATH do processo que roda o Claude Code (`node --version`). O pacote foi testado com Node v24 [V]; usa apenas `node:fs`, `node:path`, `node:url`, `node:child_process` (Node 18+ deve bastar) [H].
- Claude Code **v2.1.295 ou superior**, necessário para a chave `onFailure` (fonte abaixo).

## Instalação

O hook vale para qualquer sessão que carregue o `settings.json` onde ele estiver registrado. Escolha um escopo:

- **Usuário** (`~/.claude/settings.json`): protege todas as suas sessões. Recomendado, porque o conector é por usuário.
- **Projeto** (`.claude/settings.json` no repositório): vale para quem abrir aquele projeto.

1. Copie `hostinger-gate.mjs` para uma pasta de hooks, por exemplo `~/.claude/hooks/` (usuário) ou `.claude/hooks/` (projeto).
2. Acrescente o bloco abaixo em `hooks.PreToolUse`, **sem sobrescrever** entradas existentes (se já houver `hooks`/`PreToolUse`, adicione um item ao array).

Escopo usuário. Em exec form (com `args`) não há shell; a documentação não descreve expansão de `~` nem de `$HOME` nesse modo [N/T], então use caminho absoluto, com barras normais também no Windows:

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "mcp__.*__(execute|multi-execute)",
        "hooks": [
          {
            "type": "command",
            "command": "node",
            "args": ["<CAMINHO_ABSOLUTO_DO_HOME>/.claude/hooks/hostinger-gate.mjs"],
            "onFailure": "block"
          }
        ]
      }
    ]
  }
}
```

Exemplos de `<CAMINHO_ABSOLUTO_DO_HOME>`: `/home/<usuario>` (Linux), `/Users/<usuario>` (macOS), `C:/Users/<usuario>` (Windows).

Escopo projeto: troque o caminho por `${CLAUDE_PROJECT_DIR}/.claude/hooks/hostinger-gate.mjs`. O placeholder `${CLAUDE_PROJECT_DIR}` aparece nos exemplos da documentação com exec form [V].

3. **Obrigatório:** mantenha as duas ferramentas genéricas em `permissions.ask`, para que toda chamada (leitura ou escrita) passe pelo humano:

```json
{
  "permissions": {
    "ask": ["mcp__*__execute", "mcp__*__multi-execute"]
  }
}
```

Regras `ask` aceitam glob na posição do nome da ferramenta, e o padrão precisa casar com o nome inteiro [V-doc]. De preferência, coloque essa regra e o registro do hook em **managed settings**, fora do alcance de escrita do agente: regras de permissão em managed settings não podem ser sobrepostas por nenhum outro nível [V-doc]. Caminho do arquivo de managed settings em cada SO e comportamento de hooks registrados ali: [VALIDAR] na documentação de settings antes de adotar. Em `settings.json` do usuário ou do projeto a regra vale, mas o agente que consegue gravar ali também consegue removê-la (limite "h").

4. Reinicie as sessões do Claude Code para recarregar os hooks e as permissões.

### A chave `onFailure: "block"`

- **Existe** [V]. Grafia exata: `"onFailure"`, valores `"continue"` ou `"block"`, em hooks do tipo `command` e `http`, e exige Claude Code v2.1.295 ou superior.
- Fontes consultadas nesta preparação: documentação oficial de hooks em `https://code.claude.com/docs/en/hooks` (via WebFetch, resumo; leitura parcial da página) e a mesma página indexada no Context7 (biblioteca `/websites/code_claude`), que traz o texto e o exemplo com `"onFailure": "block"` em `PreToolUse`. Obs.: `docs.claude.com/en/docs/claude-code/hooks` não foi usado; o endereço atual da documentação é o de `code.claude.com`.
- Comportamento documentado: sem `onFailure`, quando o hook falha ou estoura o tempo, a ação segue. Com `"block"`, em `PreToolUse` a falha bloqueia a chamada (a mensagem traz `failed; blocking because onFailure is "block"`, ou `timed out` no caso de timeout).
- Independente de `onFailure`: o exit 2 de um `PreToolUse` bloqueia a chamada; outros códigos diferentes de zero são erro não bloqueante e a ação prossegue, salvo `onFailure: "block"`. O gate usa exit 2 para bloquear, de modo que o bloqueio por política não depende de `onFailure`. O `onFailure: "block"` cobre o outro caso: gate que não executa (caminho errado, script quebrado, timeout).

## Exceção de uso único

Para autorizar **uma** escrita específica já aprovada, o dono cria o arquivo `hostinger-gate.allow-once.json` **na mesma pasta do script instalado** (o gate resolve a pasta por `import.meta.url`, não pelo diretório de trabalho):

```json
{
  "operations": ["vps_snapshots_create"],
  "expires": "2026-01-15T18:00:00Z",
  "reason": "A-00 aprovação registrada no chat (exemplo)"
}
```

Os valores acima são sintéticos. Regras [V, conferidas por teste e leitura do código]:

- `operations`: lista de nomes de operação. **Repetições contam usos**: `["x", "x"]` libera duas chamadas de `x`. Cada uso remove um item; quando a lista esvazia, o arquivo é apagado.
- `expires`: data-hora ISO-8601, de preferência em UTC com `Z`. Passada essa hora, a exceção não vale. Se faltar ou for inválida, é tratada como expirada. **Teto de 2 h:** se `expires` estiver mais de 2 h à frente do momento da chamada, a exceção é **recusada** (exit 2, log `EXCECAO recusada`, arquivo mantido). O teto é medido a cada chamada, contra o relógio da máquina: ele limita a janela de validade restante, não prova quando o arquivo foi criado.
- `reason`: precisa **começar** com o ID da aprovação registrada, no padrão `/^(A|U|T)-\d+/` (por exemplo `A-00 ...`). Sem isso, a exceção é **recusada** da mesma forma. O texto é copiado para o log. O gate confere só o formato do ID, não se a aprovação existe.
- Exceção recusada (teto ou ID) **não é apagada nem consumida**: fica como evidência até o dono corrigi-la ou removê-la.
- A exceção só é consultada quando uma chamada seria bloqueada. Uma chamada cuja lista de operações inclui algo **não coberto** continua bloqueada e o arquivo **não é consumido**. Em `multi-execute`, todas as operações fora da allowlist precisam estar cobertas na mesma chamada.
- Um arquivo expirado é apagado na primeira chamada bloqueada que o encontrar.
- A exceção vale para o **nome da operação**, não para seus argumentos (qual VM, qual snapshot). Confira os argumentos na hora de aprovar.
- **Quem cria:** o dono da decisão (humano que responde pela aprovação), depois de registrar a aprovação com ID. O agente não deve criar nem editar este arquivo por conta própria, mas o gate não consegue impedir isso (ver limite "h"); a regra `ask` continua pedindo confirmação mesmo com a exceção válida.

## Log

`hostinger-gate.log`, ao lado do script instalado, uma linha por evento, no formato `<ISO-8601 UTC> <mensagem>` [V]:

| Linha | Quando |
|---|---|
| `EXCECAO usada: <operações> \| motivo: <reason>` | exceção consumida; a chamada passou |
| `EXCECAO expirada e removida` | arquivo de exceção vencido foi apagado |
| `EXCECAO recusada: expires acima do teto de 2 h: "<expires>"` | `expires` mais de 2 h à frente; nada é liberado e o arquivo permanece |
| `EXCECAO recusada: reason sem ID de aprovacao no inicio (...)` | `reason` não começa com `A-`, `U-` ou `T-` seguido de número; nada é liberado e o arquivo permanece |
| `EXCECAO ilegivel: <erro>` | o arquivo existe mas o JSON não pôde ser lido ou gravado; nada é liberado e o arquivo permanece |
| `BLOQUEADO: <operações>` (ou `(vazio)`) | chamada bloqueada com exit 2 |

Entrada que não é JSON sai com exit 2 e mensagem em stderr, **sem** linha no log. Falha ao gravar o log é silenciosa (o gate não deixa de funcionar por isso).

## Limites (leia antes de adotar)

- **(a) Allowlist explícita.** Se a Hostinger acrescentar operações de leitura, elas ficam bloqueadas até alguém editar `ALLOW` por PR revisada. Operação nova de escrita já nasce bloqueada. É o comportamento desejado, mas gera atrito.
- **(b) O matcher é amplo.** `mcp__.*__(execute|multi-execute)` pega **qualquer** servidor MCP com ferramenta chamada exatamente `execute` ou `multi-execute`, não só o da Hostinger. Ferramenta de outro MCP com esse nome também passa pelo gate e será bloqueada se a operação dela não estiver na allowlist (ou se não tiver o campo `operation`). Se isso incomodar, restrinja o matcher ao identificador do conector Hostinger na sua instalação; o identificador muda ao reconectar [I].
- **(c) Outros nomes saem com 0.** O gate só avalia nomes que terminam em `__execute` ou `__multi-execute`. Qualquer outra ferramenta (por exemplo `search`, ou `execute_extra`) passa sem objeção.
- **(d) Falha aberta sem `onFailure`.** Segundo a documentação, sem `onFailure: "block"` uma falha do hook (incluindo não conseguir iniciar o comando) não bloqueia a ação [V]. Se `node` não estiver no PATH, a documentação lista "não consegue iniciar" como falha de hook, mas o texto consultado não descreve com precisão o caso do executável ausente em exec form; que o `onFailure: "block"` bloqueie nesse caso é [H]. **Teste na sua máquina** (item "Como testar", passo 3).
- **(e) Sem trava de concorrência.** Duas chamadas simultâneas podem ler o mesmo arquivo de exceção e usá-lo duas vezes, ou sobrescrever uma à outra ao decrementar. O gate não usa lock.
- **(f) `multi-execute` vazio.** `steps` vazio ou ausente é bloqueado. Idem `execute` sem `operation`.
- **(g) Não substitui permissões nem revisão humana.** O gate decide só pelo nome da operação. Mantenha as permissões do conector (token com o mínimo necessário) e a aprovação humana para escrita.
- **(h) Não é sandbox nem controle de integridade (risco explícito).** Um agente que executa comandos pode editar o gate, o `settings.json` ou criar uma exceção que o gate aceita (prazo dentro do teto e `reason` com ID no formato certo). Regras `permissions.deny` de Read/Edit **não** resolvem: elas não se aplicam a um script Node ou Python que abre arquivos por conta própria [V-doc]. Além disso, em `bypassPermissions` a escrita em `.claude` é permitida, e no modo `auto` vai para o classificador [V-doc]. Mitigações: (1) regra `ask` para `mcp__*__execute` e `mcp__*__multi-execute` (obrigatória, seção "Instalação"), de preferência em managed settings, junto com o registro do hook; (2) opcional: instalar o gate e a pasta da exceção como somente leitura para o usuário do SO que roda o agente, ou usar sandbox [N/T].
- **(i) Matcher não testado ponta a ponta.** O teste exercita o script, não o roteamento do Claude Code até ele [N/T]. O registro funcionou para quem o usa hoje [I].

## Como testar

Na pasta do pacote:

```bash
node test-hostinger-gate.mjs
```

O teste copia o gate para `.test-run-<pid>` dentro da própria pasta, roda ali, e remove o subdiretório ao final (bloco `finally`). Não usa `/tmp`, não toca no log nem na exceção do gate instalado. Imprime `PASS`/`FAIL` por caso e sai com código 1 se algo falhar. Cobre: leitura passa; escrita sem exceção é bloqueada e logada; exceção de uso único (primeiro uso passa, arquivo some, segundo bloqueia; repetições contam usos); exceção expirada (bloqueia, arquivo apagado, log); operação não listada na exceção (bloqueia, JSON intacto byte a byte); `multi-execute` com duas leituras, com leitura mais escrita, vazio e ausente; ferramenta de outro nome; entrada inválida; exceção ilegível; teto de 2 h (agora + 3 h e 2099 recusados com o JSON intacto; agora + 1 h 55 min passa); `reason` sem ID, com ID fora do início, `A-` sem número, ausente ou com prefixo fora do padrão (recusados), e `U-`/`T-` (passam).

Verificação da instalação, sem chamar a Hostinger:

1. `echo '{"tool_name":"mcp__x__execute","tool_input":{"operation":"vps_virtual-machines_list"}}' | node <caminho>/hostinger-gate.mjs; echo $?` deve imprimir `0`.
2. Com `"operation":"vps_snapshots_create"`, deve imprimir `2` e uma linha `BLOQUEADO` no log (cria `hostinger-gate.log` ao lado do script instalado).
3. Para conferir o `onFailure: "block"`, renomeie temporariamente o script instalado, peça ao Claude uma consulta de leitura e confirme que a chamada é **bloqueada** com `failed; blocking because onFailure is "block"`; depois restaure o nome. Teste o caso do `node` ausente apenas se puder (por exemplo, numa sessão com PATH sem node) e registre o resultado.

## Rollback

1. Remova a entrada do hook do `settings.json` (o item do `PreToolUse` com este matcher).
2. Apague `hostinger-gate.mjs`, `hostinger-gate.log` e, se existir, `hostinger-gate.allow-once.json` da pasta de instalação.
3. Reinicie as sessões.

Nada mais é alterado por este pacote.

## Adoção pelos demais usuários (Adriano e Fernando)

Pré-requisito: a PR deste pacote revisada e integrada pelo dono; só então siga os passos. Cada pessoa faz no seu próprio computador, com a própria conta.

1. Confirme as versões: `claude --version` (precisa de 2.1.295 ou superior) e `node --version` (qualquer versão atual).
2. Obtenha o pacote do repositório (`ops/claude-code/`) e rode `node test-hostinger-gate.mjs` ali. Todos os casos devem passar.
3. Crie a pasta `~/.claude/hooks/` se não existir e copie `hostinger-gate.mjs` para ela.
4. Abra `~/.claude/settings.json` e acrescente o bloco da seção "Instalação" dentro de `hooks.PreToolUse`, com o **seu** caminho absoluto, e a regra `ask` obrigatória para `mcp__*__execute` e `mcp__*__multi-execute` (ou confirme que ela já vem de managed settings). Faça cópia de segurança do arquivo antes. Não cole segredos nem outros trechos do settings de outra pessoa.
5. Reinicie as sessões do Claude Code.
6. Execute a "Verificação da instalação" (passos 1 a 3 acima) e confirme o resultado.
7. Registre, no canal combinado (GitHub/Paperclip), o resultado por item: recurso identificado (conector Hostinger), configuração distribuída (hook instalado), identidade usada, leitura testada (passa), escrita testada (bloqueada), consumidor onde testou (Claude Code no seu computador) e versão do Claude Code.
8. Exceções de escrita: peça ao dono da decisão. Ele registra a aprovação com ID e cria o `hostinger-gate.allow-once.json` na pasta de instalação do script, com `expires` no máximo 2 h à frente e `reason` começando pelo ID (`A-`, `U-` ou `T-` seguido de número). A chamada ainda passa pelo prompt da regra `ask`.
9. Mudanças na allowlist: abra PR no repositório; não edite a cópia instalada à mão.
