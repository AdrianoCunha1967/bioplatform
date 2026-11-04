# Estado verificado em 03/11/2026

Status: **Rascunho IA**. Levantamento somente leitura, elaborado com apoio de IA (Claude Sonnet 5.5). Não é aceite humano, não ativa nada e não cumpre nenhum gate de `RELEASE-GATES.md`. Os fatos valem para o instante da consulta; revalidar antes de agir. Nenhum segredo, endereço de rede ou e-mail foi copiado para este documento.

Legenda: **[V]** verificado por consulta direta; **[I]** informado pelo dono ou por documento, sem reverificação; **[H]** hipótese a validar; **[N/T]** não testado.

## 1. Resumo

1. [V] `main` do `bioplatform` em `ed92684` (merge da PR #11, assinatura válida). Única PR aberta: #12, em rascunho. A suíte sintética roda 269 testes em 11 módulos, sem falha, com Python 3.12.
2. [V] O ruleset `main-signed-history` exige commits assinados e bloqueia force-push e exclusão da `main`. Não exige PR, aprovação nem checks: a revisão humana é procedimento, não controle técnico.
3. [V] O workflow de CI tem piso de 226 testes contra 269 reais e lista 8 dos 11 módulos como obrigatórios. Até 43 testes, ou três módulos inteiros, poderiam sumir sem falhar a CI.
4. [V] O organograma do dono (24 agentes) confere com os 24 agentes do Paperclip. A Meta #4 do repositório legado ainda diz 14.
5. [V] Há 3 aprovações `budget_override_required` pendentes no Paperclip (criadas em 01 e 02/11). O conector não decide aprovações.
6. [V] Recuperação não comprovada: 1 backup da VPS (02/11), nenhum snapshot confirmado, nenhum restore provado, backup do Paperclip gerenciado desconhecido.
7. [V] E-mail e agenda: existe identidade Microsoft 365 (Graph) para a conta do dono, com escopos só de leitura. [I] Existe também uma fundação Google Workspace de 24/10, sem corte de MX. O provedor canônico está em aberto.

## 2. GitHub: `gscunha-22/bioplatform`

| Item | Resultado | Confiança |
|---|---|---|
| Visibilidade e branch padrão | Privado; `main` | [V] |
| HEAD de `main` | `ed92684`, merge da PR #11, assinatura válida | [V] |
| Ruleset ativo | `main-signed-history`: assinatura obrigatória, sem force-push, sem exclusão, sem bypass; sem regra de PR, aprovação ou checks | [V] |
| Proteção clássica de branch | Ausente (404); a proteção vem do ruleset | [V] |
| Checks nas PRs | Dois jobs do GitHub Actions e `SonarCloud Code Analysis`, um app de terceiros (`sonarqubecloud`) que não aparece em nenhum arquivo do repositório | [V] |
| PRs abertas | #12 (rascunho), `c1/m06-broker-adapter-20261101`: altera o workflow de CI e adiciona o adaptador de captura do broker M06 com 7 documentos | [V] |
| Branches remotas | 12 além da `main`; 11 sem commit fora da `main` (já integradas); só a da PR #12 tem 1 commit à frente | [V] |
| Revisão independente da PR #12 | "Apto com ressalvas", entregue ao dono na sessão de 03/11; a lacuna de CI abaixo foi conferida diretamente | [V] |

CI (`.github/workflows/offline-contracts.yml`, na `main`):

- Exige Python 3.12, nega sockets comuns e fixa o checkout por SHA. [V]
- `required_modules` lista 8 módulos e existem 11. Ficam de fora `tests.common.test_admission_candidate` (16 testes), `tests.common.test_source_fencing_artifact` (1) e `tests.document_access.test_stream_capture` (17). [V]
- O piso é 226 (linhas 74 e 77) e a contagem real é 269. Os 8 módulos obrigatórios somam 235, acima do piso. [V]
- O segundo job instala dependências com `--require-hashes` e roda os testes RAB. [V]

## 3. Qualificação das integrações (7 níveis do projeto)

N1 recurso identificado · N2 configuração registrada · N3 autenticação válida · N4 identidade e permissões confirmadas · N5 ferramentas carregadas · N6 leitura funcional · N7 escrita ou execução testada.

| Integração | N1 | N2 | N3 | N4 | N5 | N6 | N7 |
|---|---|---|---|---|---|---|---|
| GitHub `bioplatform` (CLI da sessão) | sim | sim | sim | parcial | sim | sim | sim (só em branch própria) |
| Paperclip (conector `Bio_Platform`) | sim | sim | sim | sim | sim | sim | não testado |
| Drive (conector da sessão) | sim | parcial | sim | parcial | sim | parcial | sim (criação em `Sessoes`) |
| Linear | sim | parcial | sim | sim | sim | sim | não testado |
| Microsoft 365 / Outlook | sim | parcial | sim | parcial | sim | não testado | não testado |
| Hostinger (conector de API) | sim | sim [I] | sim | parcial | sim | sim | não testado |
| VPS `srv2094389` / Codex | sim | sim [I] | fora do alcance da sessão | n/t | n/t | parcial (só pela API da Hostinger) | n/t |
| n8n | informado [I] | não | não | não | não | não | não |
| ERPNext | inexistente | n/a | n/a | n/a | n/a | n/a | n/a |

Notas por linha:

- **GitHub:** o push da branch desta PR funcionou e o primeiro commit foi assinado e verificado pelo GitHub como o usuário `claude` (identidade da sessão Claude), e não como `gscunha-22`. Isso satisfaz o ruleset, que pede assinatura válida. O gate 2 de `RELEASE-GATES.md` fala em "identidade correta", e decidir se `claude` serve como assinador é do dono (D11). N4 fica parcial porque o escopo exato do token da sessão não foi listado. Nenhum push à `main` foi feito.
- **Paperclip:** pessoa `Bio_Platform`, empresa Biolaw Consultoria Ambiental (prefixo BIO, ativa), escopos `read`, `write`, `configure` e `offline_access`. Nenhuma tarefa ou agente foi criado ou alterado, para não consumir orçamento.
- **Drive:** lê `Sessoes/` e o acervo e tem permissão para criar arquivos nela, mas não encontrou o arquivo do Shared Drive citado no registro de 24/10. O proprietário da pasta `Sessoes` é uma conta Gmail pessoal, e o arquivo criado pelo conector saiu em nome da mesma conta, o que indica que o conector autentica como ela [V]. Exclusão e lixeira seguem bloqueadas por política. N7: o registro de sessão desta entrega foi criado em `Sessoes` (recibo no corpo da PR); edição e exclusão não foram testadas.
- **Linear:** identidade, times, projeto e issues lidos; plano M01–M17 sem atualização desde 01/11. N7 não testado.
- **Microsoft 365:** identidade da conta do dono confirmada. Escopos concedidos: leitura de e-mail, calendário, arquivos, sites, Teams (chats e canais) e reuniões. Nenhum escopo de envio ou escrita. Nenhuma busca de e-mail ou calendário foi executada.
- **Hostinger:** lidos VPS, backups, Docker, DNS e hospedagem. Nenhuma operação de escrita foi chamada, de propósito.
- **VPS:** a sessão não tem SSH. O que se sabe vem da API da Hostinger e do inventário owner-confirmed de 31/10.
- **n8n:** o endereço e o endpoint MCP foram informados pelo dono; não há conector na sessão e nenhum workflow ativo está registrado.
- **Outros:** TinyFish e Context7 estão presentes na sessão e não foram testados nesta entrega. O Exa falhou na primeira tentativa e não foi requalificado.

## 4. Paperclip e organograma

- [V] 24 agentes, com BioZero na coordenação. Os seis especialistas técnicos conferidos reportam a BioTecnica: BioGeologia, BioSocioambiental, BioFauna, BioGeoprocessamento e BioEngenhariaAmbiental em `codex_local` (gpt-5.4-mini), e BioDadosAmbientais em `gemini_local`.
- [V] 3 aprovações `budget_override_required` pendentes: duas de 01/11 (18:26 e 18:40 UTC) e uma de 02/11 (05:55 UTC). [H] A relação com as pausas de agentes e com a BIO-68 não foi verificada.
- [V] BIO-68 (bloqueada, prioridade alta): recuperar recibos de execução; "Atendimento" e "Relatórios" bloqueados. O texto da tarefa registra que não há ACK do coordenador (F1) nem da futura frente F5. BIO-81 (em revisão, prioridade alta): validar o pacote factual antes de delegar de BioZero para Gavião. BIO-84 (bloqueada, prioridade baixa) é filha da BIO-81.
- [I] Versão do Paperclip investigada: 2026.1023.0, commit `1b4c8038` (texto da BIO-68; coincide com o health do M00). Não comprova a origem do build nem a relação com a base pública.

## 5. Infraestrutura e recuperação

- [V] Docker na VPS: dois projetos compose. `drive-vps` tem 1 contêiner `document-helper`, em execução há cerca de 45 horas, sem portas publicadas. O outro é um smoke test de 30/10, encerrado. Nenhum é Paperclip nem n8n. Não há referência a `drive-vps` em `bioplatform` nem no `main` do legado. [H] Pode vir do checkout que existe só na VPS.
- [V] DNS da zona de infraestrutura: o apex tem registro A para o IPv4 da VPS (coincide com o inventário owner-confirmed) e `www` aponta para o apex. `paperclip` e `n8n` são ALIAS para o mesmo alvo da CDN da Hostinger. [H] Os dois aplicativos são gerenciados fora da VPS. A origem exata do Paperclip continua sem prova (`REPOSITORY-BOUNDARIES.md`).
- [V] Backups: 1 backup da VPS (02/11). Nenhum snapshot confirmado. Nenhum restore provado (M02 e M04 pendentes). Backup do Paperclip gerenciado: desconhecido, porque o aplicativo não aparece nas operações do conector.
- [I] Inventário owner-confirmed de 31/10: sem credenciais registradas, deploys desabilitados e Paperclip fora da VPS.
- [I] A decisão de backup do legado (`BACKUP-RECOVERY-DECISION.md`) separa o Passo A (inspeção de leitura, feito em parte nesta consulta) do Passo B (criar snapshot, exige autorização expressa). "Backup existe" não equivale a "recuperação comprovada".

## 6. Divergências

| ID | Divergência | Evidência |
|---|---|---|
| DV-01 | A Meta #4 (repositório legado) diz 14 agentes; o Paperclip tem 24 | [V] texto da issue e listagem de agentes |
| DV-02 | `REPOSITORY-BOUNDARIES.md`, `README.md`, `STATUS.json` e `MANIFEST.json` descrevem estados anteriores (nome "proposto", estágio M10/M11, manifestos históricos) | [V] leitura dos arquivos contra a `main` |
| DV-03 | Os documentos citam uma origem `hostingersite` "não comprovada" para o Paperclip; o DNS usa alias de CDN e o aplicativo não é visível ao conector | [V] DNS e operações do conector; [H] são a mesma origem |
| DV-04 | O papel do n8n como "integrações determinísticas" é alvo sem prova: alias para a mesma CDN, sem conector, workflows do legado inativos | [V] DNS; [I] workflows |
| DV-05 | E-mail e agenda: o Master M1 prevê Outlook (Microsoft 365); o ADR-0003 do legado montou Google Workspace com Domain-Wide Delegation para Gmail e Calendar | [V] identidade Graph; [I] registro de 24/10 |
| DV-06 | Drive: registros em conta pessoal; `00-LEIA-PRIMEIRO` aponta o legado; Shared Drives de 24/10 não encontrados pela sessão | [V] leitura e consulta de metadados |
| DV-07 | Serviço `drive-vps` em execução sem rastro nos repositórios lidos | [V] Docker e busca textual |
| DV-08 | Recuperação não comprovada: 1 backup, nenhum snapshot confirmado, nenhum restore | [V] operações de leitura da Hostinger |
| DV-09 | Trabalho que existe só na VPS (branch `goal/setup-evolution-20261027`, 223 candidatos) é ponto único de falha | [I] `AGENTS.md` e `REPOSITORY-BOUNDARIES.md` |
| DV-10 | CI com piso 226 contra 269 reais e três módulos fora da lista obrigatória | [V] workflow e contagem local |
| DV-11 | Ruleset sem exigência de PR, aprovação ou checks | [V] API de rulesets |
| DV-12 | Plano M01–M17 do Linear sem atualização desde 01/11 | [V] leitura do projeto e das issues |
| DV-13 | 3 aprovações de orçamento pendentes e BIO-68 bloqueada, com handoff sem ACK | [V] Paperclip |
| DV-14 | Sem política de dados por provedor de IA nem por app de terceiros nos repositórios lidos. Há três famílias de modelos em uso (OpenAI via `codex_local`, Google via `gemini_local`, Anthropic) e o SonarCloud analisa as PRs sem constar na documentação | [V] adaptadores e checks; [H] ausência de política, por busca textual em `bioplatform` |
| DV-15 | Método de construção triplicado: builders FastAPI do legado, skills do plugin `biolaw-ambiental` e skills do Paperclip | [V] inventário das três fontes |
| DV-16 | Grafia `Gavião` (Paperclip) contra `Gavillon` (projeto) | [H] |

## 7. Limites desta verificação

Não foi feito, ou não foi testado:

- Nenhuma escrita em Paperclip, Linear, n8n, Outlook ou Hostinger; nenhuma tarefa ou agente criado; nenhum push ou comentário em repositórios legados.
- Nenhuma leitura de e-mail ou calendário; nenhum acesso à VPS; nenhuma verificação do fork público do Paperclip.
- Nenhuma inspeção do conteúdo de módulos, matriz e catálogos do legado em busca de dado de cliente.
- A suíte foi executada localmente com um driver equivalente à descoberta da CI, sem o bloqueio de sockets. A CI real do GitHub não foi reexecutada.
- O estado de backups, aprovações e contêineres muda com o tempo.

## 8. Como reproduzir (sem segredos)

- GitHub: API REST em `repos/gscunha-22/bioplatform` (`branches`, `pulls`, `rulesets`, `compare/main...<branch>`). A API GraphQL fica bloqueada no ambiente da sessão.
- Paperclip: `paperclip_connection`, `paperclip_list_agents`, `paperclip_pending_approvals` e `paperclip_search_tasks` (BIO-68 e BIO-81).
- Hostinger: `vps_docker_list`, `dns_records_list` e as operações de leitura de backups, todas somente leitura.
- Microsoft 365: `get_me` e `get_granted_scopes`.
- Testes: descoberta `unittest` em `tests/` com Python 3.12, esperando 269 casos em 11 módulos na `main` `ed92684`.
