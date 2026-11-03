# Mapa de repositórios, acervos e fontes de verdade

Status: **Rascunho IA**, elaborado com apoio de IA (Claude Sonnet 5.5) em 03/11/2026, pendente de revisão humana e de aceite do dono. Não ativa serviço, não autoriza migração e não substitui `SYSTEM-OWNERSHIP.md` nem `RELEASE-GATES.md`. Complementa `REPOSITORY-BOUNDARIES.md`, cuja frase sobre `gscunha-22/bioplatform` ser "nome proposto" ficou desatualizada: o repositório existe e é privado (ver `STATE-VERIFIED-20261103.md`).

Legenda: **[V]** verificado por consulta direta em 03/11/2026; **[I]** informado pelo dono ou por documento, sem reverificação; **[H]** hipótese a validar; **[N/T]** não testado.

## 1. Designação

`gscunha-22/bioplatform` é o repositório oficial e atual da plataforma. [I] O dono (Guilherme Cunha) declarou isso na sessão de 03/11/2026. [V] O repositório é privado, a branch padrão é `main`, o HEAD `ed92684` tem assinatura válida e o ruleset `main-signed-history` está ativo.

- Código, contratos, runbooks, ADRs técnicos e handoffs novos entram aqui, por PR revisada e commit assinado.
- Os demais repositórios mantêm histórico e função próprios. Nada é copiado em bloco.
- O prompt do projeto ainda lista `copiloto-ambiental-platform` como "indicado como canônico". A declaração do dono prevalece, e o legado passa a ser fonte de reuso por whitelist.

## 2. Repositórios

| Repositório | Visibilidade | Papel | Estado em 03/11/2026 | Regra |
|---|---|---|---|---|
| `gscunha-22/bioplatform` | privado [V] | Oficial: contratos offline, testes sintéticos, runbooks, ADRs, handoffs | `main` em `ed92684`; PR #12 aberta (rascunho); 11 das 12 outras branches remotas já integradas à `main` [V] | Único destino de código novo. Sem segredos nem dado real de cliente |
| `gscunha-22/copiloto-ambiental-platform` | privado [V] | Legado funcional: builders FastAPI de PBA e ofício, travas G1–G8 e A1–A5, 18 módulos, matriz condicionante×programa, pgvector, workflows n8n inativos [I]; hospeda a Meta #4 | Último push em 01/11; PRs #5 e #6 em rascunho; Meta #4 aberta e ainda descreve 14 agentes [V] | Reuso por whitelist (seção 5). Nenhum push novo sem decisão do dono |
| `gscunha-22/ai-engineering-hostinger` | privado [V] | Histórico de engenharia da VPS: fechamento P1–P5, disciplina de evidência, perfis de sandbox, gitleaks, decisão de backup "preparado, não executado" [I] | `main` em `a01d184` (27/10), igual ao checkout local [V]. A branch `claude/lucid-maxwell-66idf7` tem 6 commits automáticos de checkpoint de sessão e nenhum trabalho de engenharia [V] | Preservar. Não rebasear, limpar nem republicar. A branch `goal/setup-evolution-20261027` e os 223 candidatos existem só na VPS [I] |
| `gscunha-22/paperclip` | público [I, `AGENTS.md`] | Base pública do motor (upstream `paperclipai/paperclip`) | Acesso não habilitado na sessão; visibilidade e conteúdo não verificados [N/T] | Nunca publicar contexto empresarial ali |

## 3. Acervos e sistemas fora do Git

| Item | Papel | Estado | Observação |
|---|---|---|---|
| Drive `BIOLAW_MasterSetup2` | Registros de sessão (`Sessoes/`), ADRs e baseline de arquitetura | Lido em 03/11 [V]. O proprietário da pasta `Sessoes` é uma conta Gmail pessoal, fora do domínio corporativo [V] | Risco de continuidade. O `00-LEIA-PRIMEIRO` apontava o repositório legado [V] |
| Shared Drives corporativos de 24/10 | 3 drives e 22 ativos sincronizados, segundo o registro do Gemini [I] | O `CLAUDE.md` citado nesse registro não foi encontrado pela identidade do conector [V] | Inacessível à sessão ou inexistente. Cópias de prompts de 24/10 podem estar obsoletas [H] |
| Acervo `Servidor Biolaw` | Fonte original | Somente leitura [I] | Nunca sobrescrever |
| Paperclip | Execução de agentes, tarefas, aprovações | Aplicação gerenciada fora da VPS [I]; DNS usa alias de CDN [V] | Ver `STATE-VERIFIED-20261103.md` |
| n8n | Integrações determinísticas (alvo) | Alias de DNS para a mesma CDN do Paperclip [V]; função não verificada | Sem conector na sessão |
| Linear | Compromissos e aceite humano (após qualificação) | Plano M01–M17 sem atualização desde 01/11 [V] | Qualificar antes de adotar |
| E-mail e agenda | Experiência principal de comunicação | Identidade Microsoft 365 confirmada [V]; Google Workspace configurado em 24/10 [I] | Decisão D2 no roadmap |
| ERPNext | Registros financeiros (após homologação) | Inexistente hoje [I] | Fora do escopo atual |
| VPS `srv2094389` | Execução Codex, checkouts, serviços auxiliares | Paperclip e n8n não rodam em contêineres da VPS [V] | Serviço `drive-vps` em execução (ver estado verificado) |

## 4. Onde registrar o quê

| Conteúdo | Fonte de verdade | Regra |
|---|---|---|
| Código, contratos, testes, runbooks, ADRs técnicos, handoffs | `bioplatform` | PR revisada, commit assinado, sem segredos |
| Execução de agentes, tarefas, aprovações de gasto | Paperclip | Aprovações só se decidem na interface do Paperclip |
| Compromissos, prazos, aceite humano | Linear, após qualificação | Até lá, fila provisória no Paperclip com migração explícita |
| Documentos de negócio, fontes autorizadas, registros de sessão | Drive, pasta autorizada | Acervo original somente leitura; exclusão e lixeira bloqueadas |
| Reconciliação e integrações determinísticas | n8n com registro persistente | Nenhum workflow ativo antes de homologação |
| Registros financeiros | ERPNext, após homologação | Pagamento e emissão exigem autoridade própria |
| Segredos e credenciais | Configuração do próprio serviço | Nunca no Git, no Drive ou no chat |

## 5. Regras para reaproveitar o legado

1. Whitelist por arquivo, com origem, direito de uso, versão, hash, revisão de segredos e destino (`RELEASE-GATES.md`, gate 3). Este mapa não autoriza nenhuma cópia.
2. Segregação por cliente (trava G4 do legado): módulos, matriz e catálogos podem embutir dado local-específico dos conjuntos de referência de GranSul/Statkraft, Pampeiro e PCH Rincão. [H] Não inspecionado. Exige inspeção de conteúdo antes de qualquer cópia; exemplos e testes usam só dados sintéticos.
3. Classes de reuso:
   - Referência (`reference_only`): ADRs 0001 a 0003 e as travas G1–G8 e A1–A5 como política textual.
   - Reescrever contra os contratos daqui (`document-ref`, `evidence-span`, ledger de tentativas): builders de PBA e ofício, sem herdar o acoplamento direto a pgvector nem a credenciais.
   - Não migrar sem decisão: workflows n8n (D5) e scripts ou MCP com Domain-Wide Delegation (D2).
4. Pacote sanitizado com manifesto de hashes. Nunca snapshots, `.env`, áudio ou PDF.

## 6. Nomes que divergem

- `bioplatform`, `BioPlatform_` e `Bio_Platform` (usuário do conector Paperclip) designam a mesma frente. `bioplatform` é o nome do repositório.
- [H] `Gavião` (agente do Paperclip, reporta a Bio_Setup) e `Gavillon` (grafia que o dono fixou para o parceiro de terminal) podem ser a mesma entidade com grafias diferentes. O dono confirma antes de qualquer renomeação no Paperclip (D10).
