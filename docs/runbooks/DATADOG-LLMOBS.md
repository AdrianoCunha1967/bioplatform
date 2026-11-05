# Runbook - Datadog LLM Observability (agentless) na VPS

> **Rascunho IA.** Nao revisado pelo RT (Adriano). Marcadores: **[V]** verificado por mim nesta preparacao; **[V-doc]** confirmado em documentacao oficial citada na secao Fontes; **[I]** informado pelo comandante e repassado; **[H]** hipotese; **[N/T]** nao testado; **[VALIDAR]** depende de checagem em fonte oficial ou na VPS.
> Este runbook **nao** contem a chave de API. Onde ela aparece: `DD_API_KEY=<no cofre; nunca no Git>`.

## Decisao recomendada

1. Servicos que rodam sob **systemd** devem se instrumentar pelo caminho **4(b)** (dois `EnvironmentFile=`; o segundo, so com o `ml_app` do servico), porque **nao exige** incluir o usuario do servico no grupo que le o arquivo; a chave **ainda chega** ao ambiente do processo do servico (`User=`) e dos seus filhos.
2. O caminho **4(a)** (wrapper) so deve ser usado para execucao manual/diagnostico, e depende de um pedido administrativo (grupo dedicado) para quem nao e do grupo `aiops`.
3. **Ate a politica D7 ser aprovada, nao enviar dado de cliente a Datadog**: usar somente dados sinteticos ou internos. Essa regra vira pre-condicao operacional no **passo 0 (bloqueante)** de 4(a) e de 4(b).
4. **Override do `ml_app` por servico:** use um segundo `EnvironmentFile=`, e nao `Environment=DD_LLMOBS_ML_APP=<app>`: o `Environment=` **e sobrescrito** quando o mesmo nome esta no arquivo apontado por `EnvironmentFile=` (ver 4b).

## 1. Finalidade

Enviar traces/spans de chamadas a LLM dos servicos da VPS (`srv2094389`) para o produto de observabilidade de LLM da Datadog, no site `datadoghq.com` [I], para ver latencia, erros, uso e custo estimado por aplicacao (`ml_app`). A documentacao atual da Datadog chama o produto de **Agent Observability** (antes, **LLM Observability**); a interface fica em `/llm/traces` [V-doc]. Neste runbook: "LLM Observability" = "Agent Observability".

Fora de escopo [I]: o hook de entrada do Datadog.

## 2. Arquitetura agentless

```
app (venv proprio, com ddtrace fixado)
  -> ddtrace-run (instrumentacao automatica das bibliotecas de LLM suportadas)
  -> HTTPS direto ao intake da Datadog (https://llmobs-intake.datadoghq.com/api/v2/llmobs) [I]
  (sem Datadog Agent local)
```

- Nao ha Datadog Agent na VPS [I]. Por isso `DD_LLMOBS_AGENTLESS_ENABLED=1` e `DD_API_KEY` sao necessarios; a documentacao da Datadog descreve esse modo como o de "sem Agent" [V-doc].
- `DD_APM_TRACING_ENABLED=false` existe porque nao ha Agent para receber traces de APM [I].
- O smoke test enviou spans; o log registrou "sent 1 LLMObs span events" para o intake acima [I]. **Spans ainda nao vistos no painel [N/T]** (ver secao 5).

## 3. Caminhos e permissoes

| Caminho | Funcao | Dono / modo | Origem |
|---|---|---|---|
| `/etc/bioplatform/datadog-llmobs.env` | Variaveis de ambiente do LLMObs (inclui a chave de API) | `root:aiops`, `0640` | [I] |
| `/opt/bioplatform-llmobs/venv` | venv **de referencia** com `ddtrace` 4.16.3 | n/d | [I] |
| `/opt/bioplatform-llmobs/smoke.py` | Smoke test que envia spans | n/d | [I] |
| `/usr/local/bin/bio-llmobs-env` | Wrapper: carrega o env e executa o comando | n/d | [I] |

Conteudo do arquivo de ambiente (valores, exceto a chave) [I]:

```
DD_API_KEY=<no cofre; nunca no Git>
DD_SITE=datadoghq.com
DD_LLMOBS_ENABLED=1
DD_LLMOBS_ML_APP=vps
DD_LLMOBS_AGENTLESS_ENABLED=1
DD_ENV=prod
DD_APM_TRACING_ENABLED=false
```

Observacoes:
- O formato deve ser `NOME=valor`, uma por linha, sem `export` (exigencia do `EnvironmentFile=` do systemd) [H]; confirmar o arquivo real na VPS [VALIDAR].
- Quem esta no grupo `aiops` le a chave. Trate a lista de membros desse grupo como lista de quem pode ver a chave.
- O `ddtrace` do venv de referencia **nao** instrumenta outros apps: cada app precisa do `ddtrace` no **proprio** venv (ver 4).

## 4. Como um servico de outro escritor se instrumenta sem tocar no arquivo de ambiente

Em ambos os caminhos: instalar `ddtrace` **no venv do proprio app**, com a versao **fixada** (ex.: `ddtrace==4.16.3`, a versao validada no smoke test [I]) no `requirements`/lockfile do app. A amostragem por `DD_LLMOBS_SAMPLE_RATE` exige `ddtrace` 4.12.0 ou superior [V-doc]; 4.16.3 atende.

**Passo 0 (bloqueante, vale para 4(a) e 4(b)).** O arquivo compartilhado liga `DD_LLMOBS_ENABLED=1`, e com isso as integracoes automaticas ficam ativas por padrao (`integrations_enabled` default `true`) e capturam **entrada e saida completas** das chamadas a LLM [V-doc]. Antes do primeiro uso do wrapper ou do passo (1) do 4(b), uma destas condicoes precisa estar cumprida:

- **(i)** atestado **registrado** (autor, data e servico) de que o servico **nao processa dado de cliente**; ou
- **(ii)** `LLMObs.register_processor(...)` que limpa `input`/`output` (ou descarta o span), ou `integrations_enabled=False`, **ativo e testado** com entrada sintetica antes do passo (1): conferir no painel (secao 5) que o span de teste chega sem entrada/saida, ou que nao chega. Ambos exigem mudanca no codigo do app (secao 6).

Sem (i) ou (ii), **nao** execute os passos seguintes. Onde registrar o atestado e quem o aceita: [VALIDAR] com o RT.

### 4(a) Pelo wrapper `bio-llmobs-env`

Antes de qualquer uso: **passo 0** (acima).

Uso [I]:

```
bio-llmobs-env <venv-do-app>/bin/ddtrace-run python app.py
```

Para trocar o `ml_app`: `DD_LLMOBS_ML_APP_OVERRIDE=<app> bio-llmobs-env ...` [I: a variavel existe; o comportamento exato do wrapper nao foi lido nesta preparacao, **N/T**].

**Ponto a investigar [H]/[VALIDAR]:** o arquivo e `0640 root:aiops`. Um usuario **fora** do grupo `aiops` nao consegue le-lo; se o wrapper executa como o usuario que o chama (nao li o script [N/T]), ele falhara com "permissao negada" para esse usuario. Pedido administrativo necessario (feito por quem tem root, nao por este runbook):

1. Opcao preferida: criar um grupo **dedicado** (ex.: `llmobs`), adicionar o usuario do servico e trocar o arquivo para `0640 root:llmobs`. Cuidado: isso **retira** o acesso de quem so estava em `aiops`, a menos que esses usuarios tambem entrem em `llmobs`. Avaliar o impacto antes [VALIDAR].
2. Alternativa: adicionar o usuario ao grupo `aiops`. Concede tambem tudo o mais que `aiops` abre; **nao recomendado**.
3. Em qualquer opcao, o usuario precisa abrir nova sessao para o grupo valer, e **todo membro do grupo passa a poder ler `DD_API_KEY`**.

Por isso o wrapper nao e o caminho recomendado para servicos: ele amplia quem enxerga a chave.

### 4(b) Por systemd (recomendado para servicos)

```ini
[Service]
User=<usuario-do-servico>
EnvironmentFile=/etc/bioplatform/datadog-llmobs.env
EnvironmentFile=/etc/<app>/llmobs-app.env
ExecStart=<venv-do-app>/bin/ddtrace-run <venv-do-app>/bin/python app.py
```

Onde `/etc/<app>/llmobs-app.env` e um arquivo **do dono do servico**, sem segredo, com uma unica linha:

```
DD_LLMOBS_ML_APP=<app>
```

**Por que dois arquivos e nao `Environment=`:**

- A documentacao do systemd lista as fontes em ordem e diz que, se a mesma variavel for definida por varias fontes, **a mais tardia vence**; `Environment=` vem **antes** de `EnvironmentFile=` [V-doc, systemd.exec(5), secao "Environment Variables in Spawned Processes"]. Logo, `Environment=DD_LLMOBS_ML_APP=<app>` seria **sobrescrito** pelo `DD_LLMOBS_ML_APP=vps` do arquivo compartilhado, e todos os spans cairiam em `ml_app:vps`, sem erro. Por isso `Environment=` nao serve para esse override.
- Entre varios `EnvironmentFile=`, o **ultimo lido prevalece** [V-doc, secao `EnvironmentFile=`]. Por isso o arquivo do app vem **depois** do compartilhado.
- Alternativas, mesmo efeito [H], **N/T**: (i) `ExecStart=/usr/bin/env DD_LLMOBS_ML_APP=<app> <venv-do-app>/bin/ddtrace-run ...` (a variavel e definida depois da montagem do ambiente do servico); (ii) `LLMObs.enable(ml_app="<app>", ...)` no codigo do app, que tem prioridade como parametro explicito [V-doc: o parametro `ml_app` "default: DD_LLMOBS_ML_APP"].

**Quem le o arquivo (o usuario do servico precisa estar no grupo?):**

- A documentacao diz que os arquivos de `EnvironmentFile=` sao lidos **pelo gerenciador de servicos "pouco antes" de o processo ser executado**, no sistema de arquivos do gerenciador e antes de bind mounts [V-doc].
- Que essa leitura e feita como **root**, e portanto o `User=` do servico **nao precisa** estar em `aiops`, e [H]/[VALIDAR]: o texto da pagina nao diz "root"; o codigo-fonte (`exec_spawn()` carrega os arquivos antes do spawn, pelo gerenciador) aponta nessa direcao [H: lido via Context7, nao e documentacao]. Valide com uma unit de teste: `User=` sem acesso ao arquivo + `systemctl status`.
- **Ressalva:** isso vale para unidades de **sistema**. Em `systemctl --user` o gerenciador roda como o proprio usuario, que entao precisa poder ler o arquivo [H].
- Se o arquivo nao existir ou nao puder ser lido, o servico **nao sobe** (a menos que o caminho tenha prefixo `-`) [V-doc]. Nao use `-` aqui: falhar alto e melhor do que rodar sem observabilidade.
- A propria documentacao do systemd avisa que variaveis de ambiente nao sao adequadas para passar segredos e sugere `LoadCredential=` [V-doc, systemd.exec(5)]. Consequencia no 4(b): `DD_API_KEY` fica no ambiente do processo do `User=` do servico e e herdada pelos processos filhos. O `ddtrace` le `DD_API_KEY` do ambiente, entao usar credenciais exigiria um wrapper: melhoria futura [H].
- Apos editar a unit: `systemctl daemon-reload` e reiniciar o servico.

Passo a passo para o dono do servico: (0) cumprir o **passo 0 (bloqueante)** do inicio da secao 4; sem ele, pare aqui; (1) instalar `ddtrace` fixado no venv do app; (2) criar `/etc/<app>/llmobs-app.env` (so o `ml_app`); (3) adicionar as duas linhas `EnvironmentFile=` e trocar o `ExecStart=` para `ddtrace-run`; (4) `daemon-reload` + restart; (5) conferir o log do servico por "sent N LLMObs span events" [I: mensagem observada no smoke test]; (6) conferir no painel (secao 5).

## 5. Como verificar no painel

Fluxo [V-doc para o caminho de interface; [N/T] para a execucao real]:

1. Abrir `https://app.datadoghq.com/llm/traces` (site `datadoghq.com` [I]; em outro site, usar o host dele).
2. No menu suspenso no canto **superior esquerdo**, escolher a aplicacao ML (`vps`, ou o `<app>` do servico) e, no menu superior direito, a visao **Traces** (a outra e **Spans**) [V-doc].
3. Ajustar o intervalo de tempo e filtrar na barra de busca por `ml_app:vps` e `env:prod`. O Trace Explorer usa a mesma sintaxe de consulta do APM [V-doc]; que `ml_app` e `env` funcionem exatamente como `chave:valor` e **[H]** (o seletor de aplicacao acima e o caminho documentado para `ml_app`).
4. Abrir um trace: a documentacao descreve uso de tokens, numero de chamadas, modelos, custo estimado e **entrada e saida completas** da chamada [V-doc] (ver riscos de PII, secao 6).

Se nada aparecer (spans do smoke test ainda **[N/T]** no painel): confirmar que a chave pertence ao mesmo site (`DD_SITE`); procurar no log do emissor a linha de envio e erros HTTP; checar a saida HTTPS da VPS ate o intake [H]; conferir que `DD_LLMOBS_ENABLED=1` e `DD_LLMOBS_AGENTLESS_ENABLED=1` chegaram ao processo; esperar alguns minutos. Alternativa de verificacao sem abrir o painel: conector/MCP da Datadog, se autenticado [N/T].

## 6. Riscos

| Risco | Descricao | Mitigacao |
|---|---|---|
| **Custo por span** | A cobranca do produto se baseia no volume de spans enviados; a amostragem reduz esse volume (`DD_LLMOBS_SAMPLE_RATE`, `ddtrace` >= 4.12.0) e nao afeta as metricas de uso e custo, porque os spans nao amostrados sao descartados depois da ingestao [V-doc]. **[VALIDAR] coerencia, apontada na revisao:** se o descarte ocorre depois da ingestao, nao esta claro se a amostragem reduz o volume faturado ou so o volume indexado; conferir na doc de faturamento antes de usar a amostragem como controle de custo. **Preco: [VALIDAR] na pagina de precos oficial da Datadog**; nao ha numero neste runbook. | Definir **orcamento** e **alerta de uso** antes de ligar em escala (a configuracao do alerta e [VALIDAR] na documentacao de faturamento/uso); comecar com amostragem e escolher a taxa com o RT/administrador; fixar o `ml_app` por servico para enxergar quem gera volume. |
| **PII e dado de cliente em prompts/respostas** | A instrumentacao automatica captura entrada e saida das chamadas a LLM e as mostra no trace [V-doc]. **Dado de cliente NAO vai a Datadog sem a politica D7 aprovada.** A D7 esta hoje como **minuta na PR 21 do repo, nao aprovada** [I]. | Ate la, **somente dados sinteticos ou internos**. Controle **antes do envio**: processador de spans no SDK (`LLMObs.register_processor(...)` com `ddtrace-run`) para limpar `input`/`output` ou impedir a emissao do span [V-doc], e `integrations_enabled=False` em `LLMObs.enable(...)` para desligar a captura automatica das integracoes [V-doc]; ambos exigem mudanca no codigo do app. O **Sensitive Data Scanner** da Datadog (regras de redigir/ocultar/hash para Agent Observability) e configurado no lado Datadog [V-doc], portanto atua **depois** que o dado chegou a Datadog [H]: **nao** atende a regra "dado de cliente nao vai a Datadog". Ajustes finos de redacao: [VALIDAR] na documentacao oficial. |
| **Rotacao da chave** | A chave de API fica em arquivo `0640 root:aiops`; todo membro do grupo a le. | (1) Criar a **nova** chave na Datadog (pelo dono da conta); (2) atualizar `/etc/bioplatform/datadog-llmobs.env` (operacao **administrativa**, root); (3) **reiniciar os consumidores** (systemd/processos que carregaram o ambiente); (4) **revogar a antiga** so depois de confirmar o envio com a nova. Nunca colar a chave em Git, chamado ou chat. |
| Ampliar o acesso ao arquivo | Conceder grupo para instrumentar via wrapper amplia quem le a chave (4a). | Preferir 4(b); se usar 4(a), grupo dedicado e lista de membros revisada. |
| Instrumentacao sem fixar versao | Atualizacao silenciosa do `ddtrace` muda o que e capturado. | Fixar versao no venv do app e revisar upgrades. |

## 7. Rollback

Operacoes **administrativas** (root); fazer com aprovacao, uma de cada vez, e conferir o resultado:

1. Remover a instrumentacao dos consumidores: tirar as linhas `EnvironmentFile=` e o `ddtrace-run` do `ExecStart=` (ou `bio-llmobs-env` das chamadas), `systemctl daemon-reload`, reiniciar; remover `/etc/<app>/llmobs-app.env`. Se quiser, `pip uninstall ddtrace` no venv do app.
2. Remover os **tres caminhos** [I]: `/etc/bioplatform/datadog-llmobs.env`, `/opt/bioplatform-llmobs` e `/usr/local/bin/bio-llmobs-env`. (Se um grupo dedicado foi criado em 4a, remover o grupo depois.)
3. Em **descomissionamento**: **revogar a chave** de API na Datadog e confirmar que nenhum consumidor a usa.
4. Conferir: `ls` nos tres caminhos (ausentes), `systemctl status` dos servicos, ausencia de novos spans no painel.

## 8. Etapa para disponibilizar aos demais usuarios

1. Esta documentacao entra no repositorio privado `gscunha-22/bioplatform` por **PR em rascunho**; revisao registrada do RT antes de qualquer uso por terceiros.
2. Administrador (root): decidir o caminho (4b para servicos) e, se houver 4a, criar o grupo dedicado e ajustar o dono do arquivo de ambiente. Nao feito aqui.
3. Antes de qualquer servico tocar dado de cliente: **D7 aprovada** (PR 21) e controles de redacao pre-envio (secao 6). Antes de qualquer instrumentacao: **passo 0** da secao 4 cumprido.
4. Cada dono de servico: instalar `ddtrace` fixado no proprio venv e aplicar o 4(b).
5. Registrar a adocao em Paperclip/Linear conforme o fluxo da organizacao [H].

## 9. Status de teste

| Item | Status |
|---|---|
| Arquivo de ambiente, `ddtrace` 4.16.3, wrapper, smoke test (envio de 1 span) | [I] feitos pelo comandante; nao reverificados nesta preparacao (sem acesso a VPS por regra do escopo). |
| Spans no painel da Datadog | **[N/T]** |
| Leitura do arquivo pelo gerenciador do systemd como root e `User=` sem grupo | [H]/[VALIDAR] (doc confirma "lido pelo gerenciador pouco antes da execucao"; "root" nao e dito). |
| Precedencia `Environment=` < `EnvironmentFile=` e "ultimo arquivo vence" | [V-doc] |
| Dois `EnvironmentFile=` para `ml_app`, `env ...` no `ExecStart=`, `LLMObs.enable(ml_app=...)` | Logica conforme a doc; **N/T** na VPS. |
| Wrapper como usuario fora de `aiops` | [H], **N/T** (script do wrapper nao lido). |
| Caminho de interface (`/llm/traces`, seletor de aplicacao, visao Traces) | [V-doc]; execucao **N/T**. Sintaxe `env:prod` **[H]**. |
| Preco, orcamento e alerta de uso | **[VALIDAR]** |
| Politica D7 | Minuta na PR 21, **nao aprovada** [I]. |
| Passo 0 (atestado registrado ou processador/`integrations_enabled=False` testado) | Pre-condicao por servico; nenhum executado nesta preparacao **[N/T]**. |

## Fontes consultadas

- systemd.exec(5), versao "latest": https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html (secoes `EnvironmentFile=` e "Environment Variables in Spawned Processes"; lida em partes). Context7: `/systemd/systemd` (trecho de `src/core/execute.c`, usado apenas como [H]).
- Datadog (Context7 `/websites/datadoghq`): https://docs.datadoghq.com/llm_observability/setup/sdk/python (amostragem; `ddtrace` >= 4.12.0), https://docs.datadoghq.com/llm_observability/instrument/sdk (parametros de `enable()`, span processor), https://docs.datadoghq.com/llm_observability/data_governance (redacao com span processors), https://docs.datadoghq.com/llm_observability/instrument/auto_instrumentation (`integrations_enabled=False`), https://docs.datadoghq.com/sensitive_data_scanner (Agent Observability), https://docs.datadoghq.com/llm_observability/investigate/querying (Trace Explorer, Traces x Spans, sintaxe do APM), https://docs.datadoghq.com/llm_observability/guide/crewai_guide.md e https://docs.datadoghq.com/integrations/openai.md (modo agentless e fluxo de visualizacao).
