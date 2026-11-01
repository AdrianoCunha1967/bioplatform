# BioPlatform_ — base do projeto

> **Estado em 1º/11/2026:** o repositório privado `gscunha-22/bioplatform` foi criado e recebeu um snapshot inicial revisado na branch `main`. A publicação não ativa serviços nem integrações. O repositório contém o que foi explicitamente versionado aqui; **não há sincronização automática comprovada** com os demais checkouts, a VPS ou o Paperclip.

O manifesto `manifests/INITIAL-20261101.json` identifica os arquivos do primeiro commit. Os manifestos M03, M06 e M10/M11 preservam os hashes dos seus snapshots históricos. Nenhum deles deve ser interpretado como manifesto de versões posteriores da árvore.

A inspeção pública de metadados M06 e três correções de invalidação foram incorporadas ao Master offline após revisão. As correções evitam invalidar derivados válidos ao recusar uma pasta inalterada e tratam de forma conservadora falhas de leitura de um arquivo acessado por atalho. Os manifestos `manifests/M06-INSPECTION-20261101.json` e `manifests/M06-FOCUSED-FIXES-20261101.json` registram snapshots do Master de origem, não a árvore deste repositório; `README.md` e `AGENTS.md` aqui têm conteúdo próprio. A frase sobre revisão pendente no documento de arquitetura e no primeiro manifesto retrata o momento anterior ao aceite offline posterior. A inspeção não ativa o broker nem comprova acesso dos agentes ao Drive.

Na etapa offline seguinte, o M06 passou a permitir uma política com pastas de projeto dentro de uma raiz canônica, preservando as verificações da cadeia de acesso. Uma lista vazia de pastas não cria essa fronteira: o consumidor deve exigir uma política confiável e explícita. O manifesto histórico de origem dessa etapa é `manifests/M06-NESTED-OFFLINE-20261101.json`. O texto da arquitetura que chama o escopo aninhado de proposta anterior à integração descreve o momento em que foi escrito; o código foi posteriormente aceito no Master offline. O broker e os agentes ainda precisam ser integrados e qualificados separadamente.

Preparação local privada autorizada em 31/10/2026 para a frente BioPlatform_. O snapshot inicial contém instruções, fronteiras, desenho de arquitetura, inventário de migração, contratos e testes offline. O PostgreSQL usado para teste sintético foi mantido em scratch privado e parado; essa prova não instalou serviço produtivo. As integrações reais seguem os gates de revisão, autorização e recuperação do projeto.

O Master M1 foi ativado pelo proprietário; o M00 foi aceito em 31/10/2026 para a execução atual aiops@srv2094389. O snapshot de planejamento continua congelado com seu estado histórico. A ativação é referenciada em docs/planning/MASTER-SOURCE.json, sem reescrever o plano ou copiar seus dados privados.

| Papel | Origem/destino | Estado e limite |
|---|---|---|
| Base do motor | gscunha-22/paperclip; upstream de referência paperclipai/paperclip | Base pública, branch padrão master segundo M00. Somente referência; vínculo exato com o deploy atual não comprovado. |
| Master empresarial | este repositório privado, gscunha-22/bioplatform | `main` publicada com assinatura verificada; a evolução das outras frentes ainda precisa ser revisada e integrada explicitamente. |
| Histórico de engenharia | /home/aiops/workspace/ai-engineering-hostinger-goal-20261027; gscunha-22/ai-engineering-hostinger | Na análise inicial, preservar branch goal/setup-evolution-20261027, base a01d184d4e3e390b7900094f033ce9947e76b4b4 e 223 candidatos. Referenciar, não importar indiscriminadamente. |

Paperclip governa tarefas e execução dos agentes; Linear compromissos e aceite humano; ERPNext registros financeiros; Drive originais e saídas autorizadas; n8n integrações e reconciliação; Outlook comunicação e agenda com o provedor efetivo ainda a identificar. A arquitetura documenta o alvo proposto e não comprova, por si só, conexões ativas. IDs nativos e a autoridade de cada sistema permanecem explícitos.

Consulte docs/architecture/SYSTEM-OWNERSHIP.md, docs/architecture/REPOSITORY-BOUNDARIES.md, migration/INVENTORY.json e docs/runbooks/RELEASE-GATES.md. A política Context7 aprovada foi verificada por SHA-256. MASTER-SOURCE.json guarda referências e hashes, sem cópias integrais do Master ou dos candidatos.

O verificador `scripts/verify-local.py` e `MANIFEST.json` são históricos do snapshot M03 de 14 arquivos: executar somente na cópia restaurada daquele snapshot. `manifests/M10-M11-20261031.json` descreve a árvore da etapa M10/M11, antes da publicação. Hash comprova integridade, não autoria criptográfica.

O workflow `.github/workflows/offline-contracts.yml` valida contratos e integrações sintéticas em PRs para `main`, pushes em `main` e execuções manuais. Ele não faz deploy nem usa credenciais de produção; seus testes não comprovam que serviços ou integrações reais estejam ativos. A rotina intercepta chamadas comuns do módulo Python `socket`, sem restringir subprocessos ou outras APIs de rede. Remoções intencionais de testes exigem atualizar a lista de módulos e o mínimo de casos no workflow. Componentes e testes conduzidos por outras frentes devem ser verificados em seus próprios ambientes e recibos; não se pode inferir seu estado a partir deste snapshot. O Paperclip é uma aplicação gerenciada separada da VPS; veja o inventário owner-confirmed. A recuperação da aplicação ainda precisa de comprovação.

## Integração das próximas alterações

1. Identificar a fonte, o responsável e a versão liberada pela coordenação; preservar os outros checkouts e evitar dois escritores no mesmo recurso.
2. Integrar apenas arquivos revisados e autorizados, sem credenciais, backups, dados reais de clientes ou payloads privados. Executar as verificações pertinentes e a busca de segredos antes de publicar.
3. Criar commits assinados e conferir o conteúdo, a assinatura e a branch remota. Publicar código ou documentação não autoriza deploy nem comprova acesso do Paperclip.

## Desenvolvimento offline M06A

A fundação M03 revisada permitiu preparar contratos e testes antes da publicação. O snapshot M03 e seu manifesto/verificador permanecem como evidência histórica no ZIP de transporte. Para a árvore ampliada, usar os testes do pacote M06A e o manifesto correspondente; o verificador M03 deliberadamente exige seus 14 arquivos históricos. Essa preparação não ativou integração ou serviço.

## Etapa atual — documentos e PostgreSQL sintético

M06 possui contratos DocumentRef/EvidenceSpan, transporte Drive somente GET, política por projeto/roots, verificação de atalhos/ACL/revisões e proposta de saída com EffectIntent. Suíte anterior à correção:80 testes PASS; correção somente de teste validada por caso focal e mutação em memória. Revisão independente final PASS. O catálogo/proveniência são locais e em memória; não constituem índice durável nem conexão funcional do BioZero ao Drive.

M06A foi exercitado em PostgreSQL16.15 real, extraído em scratch privado, socket Unix0700, fsync/synchronous_commiton:10 grupos e2casos focais passaram. Dump restaurado em outra base sintética com chaves/hashes iguais; servidor parado. A prova não cobre recuperação Paperclip, storage/powerloss, autorização nativa nem dispatcher HTTP/ACK produtivo. Consulte os recibos externos no STATUS.json.

As integrações reais e a configuração da aplicação continuam atrás dos gates M02/M01/M04/M15 correspondentes. O arquivo targets.example.json permanece histórico; targets.owner-confirmed-20261031.json registra a separação de recursos sem habilitar deploy.

## Linear e comunicação — integração offline revisada

Os pacotes M10/M11 foram integrados por whitelist de 12 arquivos, com hashes e 39 arquivos anteriores preservados. A suíte conjunta passou 165 testes sintéticos: contratos comuns, documentos, ponte Linear e comunicação. As revisões independentes passaram após uma correção em cada pacote. Logs, preimages e manifests privados dos workers ficaram no scratch, fora desta árvore.

M10 verifica webhook, vincula IDs exatos, mantém os campos sob seus donos canônicos e prepara planos sem aceitar conclusão técnica como aceite empresarial. Antes de executar qualquer plano, o runtime ainda precisa conferir a revisão atual do Paperclip e o alvo Linear; a flag de precondição no plano não executa esse controle. Persistência real, CAS, registro do webhook e testes externos continuam pendentes.

M11 vincula remetente/destinatários/anexos, trata resultado desconhecido e distingue série/ocorrência e timezone. O contrato Graph é condicional ao destino Outlook; ele recusa confirmação de projeção Google. O snapshot não habilita provedor, autoridade nativa, envios ou convites.

Na verificação registrada em 31/10, o acesso hPanel foi comprovado via perfil KERNEL separado, inclusive após trocar de navegador sem novo login, e a aba Backups do Paperclip gerenciado estava vazia. Essa observação histórica não propaga credenciais aos agentes, nem comprova restauração ou habilita deploy.
