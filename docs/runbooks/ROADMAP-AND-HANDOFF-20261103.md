# Roadmap de harmonização e handoff, 03/11/2026

Status: **Rascunho IA**, elaborado com apoio de IA (Claude Sonnet 5.5), pendente de revisão humana. Nada aqui é autorização: cada ato que gasta, publica, apaga, amplia acesso ou muda produção exige autorização expressa do dono para aquele ato.

Referências: `docs/architecture/REPOSITORY-MAP.md` (papéis), `docs/architecture/STATE-VERIFIED-20261103.md` (fatos e divergências DV-xx) e `RELEASE-GATES.md` (gates 1 a 7).

Critério de conclusão da frente de harmonização: (1) esta PR integrada; (2) cada divergência DV-01 a DV-16 corrigida, aceita pelo dono ou com responsável e prazo; (3) `00-LEIA-PRIMEIRO` do Drive e o plano do Linear alinhados ao `bioplatform`; (4) recuperação provada (gate 5). Os itens 3 e 4 dependem de decisões da seção 1.

## 1. Decisões que só o dono toma

| ID | Decisão | Recomendação | Efeito |
|---|---|---|---|
| D1 | As 3 aprovações `budget_override_required` pendentes no Paperclip | Ler a BIO-68 e decidir na interface do Paperclip. Nenhuma sessão de IA decide | Gasto com modelos. [H] Pode destravar agentes pausados |
| D2 | Provedor canônico de e-mail e agenda: Microsoft 365 ou Google Workspace | [H] Manter Microsoft 365 como destino, alinhado ao Master M1 e à identidade Graph viva, e limitar o Google ao Drive até o Workspace corporativo ser provado | Define o contrato M11 e o destino do ADR-0003 do legado (Domain-Wide Delegation com Gmail e Calendar). O corte de MX estava sem decisão em 24/10 [I] |
| D3 | Endurecer a `main`: exigir PR e os dois jobs de CI | Autorizar, sem contagem de aprovações. A conta única que abre as PRs não pode aprová-las. Um segundo revisor humano permitiria exigir 1 aprovação | Reversível. Hoje um commit assinado pode ir direto à `main` (DV-11) |
| D4 | Passo B da decisão de backup: criar snapshot da VPS | Autorizar depois de conferir o custo no painel da Hostinger | Pode gerar custo. Snapshot não prova restauração |
| D5 | Papel do n8n: manter, adiar ou descartar | [H] Adiar até a recuperação do Paperclip ser provada | Sem workflow ativo e sem conector |
| D6 | Custódia do Drive: mover `BIOLAW_MasterSetup2` para conta corporativa | Decidir depois de D2 | Hoje o proprietário é conta pessoal. Mudar propriedade exige autorização |
| D7 | Política de dados por provedor de IA e por app de terceiros com acesso ao repositório (inclui o SonarCloud) | Aprovar uma tabela provedor × classe de dados antes de enviar conteúdo sensível e conferir o escopo da instalação do SonarCloud | Três famílias de modelos e um app de terceiros em uso, sem política escrita (DV-14) |
| D8 | Acesso de escrita da sessão ao legado (Meta #4, PRs #5 e #6) e ao Linear (qualificar escrita, sincronizar M01–M17) | Autorizar com escopo limitado a comentário e status, sem apagar nada | Ampliação de acesso |
| D9 | Limpeza das 11 branches remotas já integradas e das branches automáticas de sessão | Autorizar por último | Destrutivo. As integradas continuam alcançáveis pelo histórico da `main` |
| D10 | Grafia `Gavião` (Paperclip) contra `Gavillon` (projeto) | Confirmar se é a mesma entidade | Renomear no Paperclip exige o escopo `configure` |
| D11 | Assinador legítimo para PRs feitas por sessões Claude (gate 2) | [H] Aceitar a identidade `claude` só para PRs de documentação; código exige o assinador do dono ou do integrador | O commit desta PR foi verificado pelo GitHub como `claude`, e não como `gscunha-22`. O ruleset aceita, mas o gate 2 fala em "identidade correta" |

## 2. Roadmap

### P0, esta semana

| # | Ação | Responsável sugerido | Critério de aceite | Reversão |
|---|---|---|---|---|
| 1 | Revisar e integrar esta PR | Guilherme, com revisão do ChatGPT/Work | Só arquivos novos em `docs/`; fatos [V] conferidos por amostragem; marcadores [H] mantidos | Fechar a PR; nada mais mudou |
| 2 | Decidir D1 | Guilherme | 3 aprovações com decisão registrada no Paperclip | Não se aplica |
| 3 | Corrigir a CI (DV-10): `required_modules` com todos os módulos e piso igual à contagem verificada, depois da PR #12 | Gavillon/Codex (dono do workflow), com revisão independente | Remover um módulo ou um teste faz a CI falhar (teste de mutação); contagem conferida na `main` | Reverter o commit |
| 4 | Provar recuperação (gate 5): opções de backup do aplicativo gerenciado no hPanel e restore isolado do banco (M04) | Guilherme (hPanel); Gavillon (restore) | Recibo de restore isolado, com versões compatíveis e rollback | Ambiente isolado; nada a reverter |
| 5 | Espelhar a Meta #4 no `bioplatform`: 24 agentes e este roadmap como checklist | Claude | Issue com links para a PR e para os três documentos | Fechar a issue |

### P1, próximas duas semanas

| # | Ação | Responsável sugerido | Critério de aceite | Reversão |
|---|---|---|---|---|
| 6 | Endurecer a `main` (D3) | Guilherme autoriza; Gavillon aplica | PR e CI obrigatórios; commit direto rejeitado em teste | Desfazer a regra no GitHub |
| 7 | Atualizar `README.md`, `REPOSITORY-BOUNDARIES.md`, `STATUS.json` e `MANIFEST.json` depois da PR #12 (DV-02), com um escritor por arquivo | Gavillon (integrador); Claude prepara o diff | Documentos sem afirmação vencida; manifestos regenerados e conferidos | Reverter o commit |
| 8 | Qualificar escrita no Linear e sincronizar M01–M17 com o estado verificado (DV-12) | Claude, depois de D8 | Uma atualização por marco com link para a PR; N7 registrado | Apagar a atualização |
| 9 | Escrever a política de dados por provedor e por app de terceiros (D7) | Claude redige; Guilherme decide | Tabela aprovada em `docs/` e referenciada por `AGENTS.md` | Reverter o commit |
| 10 | Inventariar `drive-vps` (DV-07): origem, imagem por digest, identidade, ACL e dados tratados | Gavillon (acesso à VPS) | Entrada em `deploy/inventory` e nota de arquitetura; vínculo com o M06 esclarecido | Reverter o commit |
| 11 | Proteger o trabalho que existe só na VPS (DV-09): pacote sanitizado por whitelist, com manifesto de hashes | Gavillon, com revisão independente | Manifesto conferido; nenhum segredo; originais preservados | Descartar o pacote |

### P2, no mês

| # | Ação | Responsável sugerido | Critério de aceite | Reversão |
|---|---|---|---|---|
| 12 | Decidir o método canônico dos builders (DV-15) | Claude propõe; Guilherme decide | ADR aceito, com PBA e ofício como primeiro par e as travas G1–G8 em fonte única | Reverter o ADR |
| 13 | n8n, se mantido (D5): conectar pelo endpoint MCP nativo | Guilherme cria o token no n8n e o configura no conector, nunca no chat | N1 a N6 comprovados em leitura; N7 só com workflow homologado | Remover o conector |
| 14 | Provedor de e-mail e agenda (D2): qualificar leitura; escrita só com escopos aprovados e contrato M11 | Guilherme (consentimento); Claude (testes de leitura) | N6 comprovado; nenhuma escrita antes da homologação | Revogar o consentimento |
| 15 | Limpar branches integradas (D9) | Guilherme autoriza; Gavillon executa | Lista conferida contra `compare` com `ahead=0` antes de cada exclusão | Recriar a branch pelo SHA registrado |

### P3

16. ERPNext depois da homologação, release controlada (gate 6) e ativação por capacidade (gate 7). Nenhum deles começa antes dos gates 1 a 5.

## 3. Conectores, plugins e skills

Só entra o que fecha uma lacuna concreta.

| Item | Lacuna | Estado | Dependências | Esforço | Prioridade |
|---|---|---|---|---|---|
| Skill `bioplatform-sessao-handoff` (nova) | Registro de sessão (ADR-0002), handoff de 6 campos e tabela de 7 níveis são refeitos à mão a cada sessão | Proposta apresentada ao dono; não instalada nem testada | Aprovação do dono; vale só nas superfícies Claude (Codex e Gemini seguem este runbook) | Baixo | P1 |
| Conector n8n (endpoint MCP nativo informado) | Sem leitura do n8n não há como qualificar o papel dele | Endpoint informado [I]; não testado | D5; token criado e configurado pelo dono nas configurações do conector | Baixo | P2 |
| Acesso de escrita aos repositórios legados e ao Linear | Anotar Meta #4 e PRs #5 e #6; sincronizar M01–M17 | Não habilitado | D8 | Baixo | P1 |
| Escopos de escrita no Microsoft 365 | Hoje só leitura | Não recomendado agora | D2, consentimento do administrador, contrato M11 | Médio | P3 |
| Drive, Linear, Paperclip, Hostinger, Microsoft 365 (leitura), TinyFish e Context7 | Já cobrem as necessidades atuais | Ver matriz N1–N7 | Nenhuma | Nenhum | Sem ação |
| Datadog, Vercel, Figma, Slack e Gmail | Nenhuma lacuna concreta identificada | Presentes na sessão | Nenhuma | Nenhum | Sem ação |

## 4. Continuidade entre frentes

- Um escritor por arquivo, checkout e recurso. Antes de editar um componente alheio, abrir issue ou comentar na existente.
- Quem recebe um handoff responde com ACK na issue ou na tarefa do Paperclip. Silêncio não transfere posse (`AGENTS.md`). A BIO-68 mostra um handoff sem ACK.
- Toda afirmação de estado leva evidência: SHA, operação ou comando, data e resultado sanitizado.
- Registro de sessão no Drive segue o ADR-0002: cabeçalho com data, agente e modelo, solicitante, objetivo e status; seções Conclusão, O que foi feito (com recibos), Achados, Decisões e Pendências.
- Resultado de outro assistente só é tratado como validado depois de ler a evidência ou refazer a verificação.

## 5. Handoff desta sessão

1. **Componente e objetivo.** Documentação de harmonização do `bioplatform`: mapa de repositórios, estado verificado e roadmap. Objetivo: alinhar GitHub, Paperclip, Drive, Linear, Hostinger e Microsoft 365 em um estado único e verificável.
2. **Estado e evidência.** `STATE-VERIFIED-20261103.md`. `main` em `ed92684`; 269 testes passam localmente com Python 3.12; a PR #12 não foi alterada.
3. **Alterações realizadas.** Três arquivos novos em `docs/`. Nenhuma alteração de código, CI, manifestos, `README.md` ou outros repositórios. Nenhuma escrita em Paperclip, Linear, n8n, Outlook ou Hostinger. O registro de sessão no Drive (ADR-0002) tem o recibo no corpo da PR.
4. **Testes e limitações.** Varredura de segredos, endereços de rede e e-mails nos arquivos novos; conferência de referências entre arquivos; `git diff --check`; suíte sintética 269/269 com driver equivalente à descoberta da CI, sem o bloqueio de sockets. Limitações: seção 7 do estado verificado.
5. **Riscos e rollback.** Risco baixo, por ser só documentação. As afirmações [H] podem estar erradas e estão marcadas. Rollback: fechar a PR ou reverter o commit.
6. **Próximo passo e responsável.** D1 (Guilherme); revisão desta PR (Guilherme, com ChatGPT/Work); correção da CI depois da PR #12 (Gavillon/Codex).
