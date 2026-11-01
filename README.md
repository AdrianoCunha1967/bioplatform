# BioPlatform_ — master candidato M1

> **Nota de 1º/11/2026:** o repositório privado `gscunha-22/bioplatform` foi criado para reunir a evolução do projeto. O conteúdo abaixo descreve o snapshot local original de 31/10; suas referências a ausência de remote e commit são históricas. A cópia para publicação e as integrações reais seguem os gates de revisão, assinatura e recuperação descritos no projeto.

O manifesto `manifests/INITIAL-20261101.json` identifica os arquivos da preparação inicial. Os manifestos M03, M06 e M10/M11 preservam os hashes dos seus snapshots históricos e não devem ser interpretados como manifesto da árvore atual.

Preparação local privada autorizada em 31/10/2026 para a frente BioPlatform_/Biolow. Este repositório contém instruções, fronteiras, desenho de arquitetura, inventário de migração e gates revisáveis. Estado: `m10_m11_offline_reviewed_hpanel_authenticated_runtime_pending`; branch `setup/master-m1`; sem commit, remote ou deploy. O runtime PostgreSQL de teste fica em scratch privado, já parado; nenhuma dependência ou serviço produtivo foi instalado por ele.

O Master M1 foi ativado pelo proprietário; o M00 foi aceito em 31/10/2026 para a execução atual aiops@srv2094389. O snapshot de planejamento continua congelado com seu estado histórico. A ativação é referenciada em docs/planning/MASTER-SOURCE.json, sem reescrever o plano ou copiar seus dados privados.

| Papel | Origem/destino | Estado e limite |
|---|---|---|
| Base do motor | gscunha-22/paperclip; upstream de referência paperclipai/paperclip | Base pública, branch padrão master segundo M00. Somente referência; vínculo exato com o deploy atual não comprovado. |
| Master empresarial | este diretório; destino proposto gscunha-22/bioplatform | Local privado por permissão 0700. Consulta anterior retornou 404; existência, acesso e privacidade remotos não comprovados. |
| Histórico de engenharia | /home/aiops/workspace/ai-engineering-hostinger-goal-20261027; gscunha-22/ai-engineering-hostinger | Preservar branch goal/setup-evolution-20261027, base a01d184d4e3e390b7900094f033ce9947e76b4b4 e 223 candidatos. Referenciar, não importar indiscriminadamente. |

Paperclip governa tarefas e execução dos agentes; Linear compromissos e aceite humano; ERPNext registros financeiros; Drive originais e saídas autorizadas; n8n integrações e reconciliação; Outlook comunicação e agenda com o provedor efetivo ainda a identificar. A arquitetura documenta o alvo proposto, sem conexões ativadas. IDs nativos e a autoridade de cada sistema permanecem explícitos.

Consulte docs/architecture/SYSTEM-OWNERSHIP.md, docs/architecture/REPOSITORY-BOUNDARIES.md, migration/INVENTORY.json e docs/runbooks/RELEASE-GATES.md. O único conteúdo transportado por cópia é a política Context7 aprovada, verificada por SHA-256. MASTER-SOURCE.json guarda referências e hashes, sem cópias integrais do Master ou dos candidatos.

O verificador `scripts/verify-local.py` e `MANIFEST.json` são históricos do snapshot M03 de 14 arquivos: executar somente na cópia restaurada daquele snapshot. A árvore atual ampliada é descrita em `manifests/M10-M11-20261031.json`. Hash comprova integridade, não autoria criptográfica.

Operações não ativadas: publicação GitHub, CI/CD, deploy, mudanças Paperclip, agentes/timers, integrações Drive/Linear/ERP/n8n/Outlook, e-mail/convites e efeitos financeiros. M03 inteiro continua pendente dos gates de destino privado, assinatura, revisão e transporte aceito. O proprietário identificou o Paperclip como aplicação gerenciada Hostinger separada da VPS; veja o inventário owner-confirmed. A recuperação da aplicação permanece não comprovada.

## Desenvolvimento offline M06A

A fundação M03 revisada permite preparar contratos e testes enquanto o destino privado/assinador são qualificados. O snapshot M03 e seu manifesto/verificador permanecem como evidência histórica no ZIP de transporte. Para a árvore ampliada, usar os testes do pacote M06A e o novo manifesto de etapa após revisão; o verificador M03 deliberadamente exige seus 14 arquivos históricos. Nenhuma integração ou serviço foi ativado.

## Etapa atual — documentos e PostgreSQL sintético

M06 possui contratos DocumentRef/EvidenceSpan, transporte Drive somente GET, política por projeto/roots, verificação de atalhos/ACL/revisões e proposta de saída com EffectIntent. Suíte anterior à correção:80 testes PASS; correção somente de teste validada por caso focal e mutação em memória. Revisão independente final PASS. O catálogo/proveniência são locais e em memória; não constituem índice durável nem conexão funcional do BioZero ao Drive.

M06A foi exercitado em PostgreSQL16.15 real, extraído em scratch privado, socket Unix0700, fsync/synchronous_commiton:10 grupos e2casos focais passaram. Dump restaurado em outra base sintética com chaves/hashes iguais; servidor parado. A prova não cobre recuperação Paperclip, storage/powerloss, autorização nativa nem dispatcher HTTP/ACK produtivo. Consulte os recibos externos no STATUS.json.

As integrações reais e a configuração da aplicação continuam atrás dos gates M02/M01/M04/M15 correspondentes. O arquivo targets.example.json permanece histórico; targets.owner-confirmed-20261031.json registra a separação de recursos sem habilitar deploy.

## Linear e comunicação — integração offline revisada

Os pacotes M10/M11 foram integrados por whitelist de 12 arquivos, com hashes e 39 arquivos anteriores preservados. A suíte conjunta passou 165 testes sintéticos: contratos comuns, documentos, ponte Linear e comunicação. As revisões independentes passaram após uma correção em cada pacote. Logs, preimages e manifests privados dos workers ficaram no scratch, fora desta árvore.

M10 verifica webhook, vincula IDs exatos, mantém os campos sob seus donos canônicos e prepara planos sem aceitar conclusão técnica como aceite empresarial. Antes de executar qualquer plano, o runtime ainda precisa conferir a revisão atual do Paperclip e o alvo Linear; a flag de precondição no plano não executa esse controle. Persistência real, CAS, registro do webhook e testes externos continuam pendentes.

M11 vincula remetente/destinatários/anexos, trata resultado desconhecido e distingue série/ocorrência e timezone. O contrato Graph é condicional ao destino Outlook; ele recusa confirmação de projeção Google. O provedor da caixa real, a autoridade nativa e os envios/convites continuam desativados.

O acesso hPanel foi comprovado via perfil KERNEL separado, inclusive após trocar de navegador sem novo login. A aba Backups do Paperclip gerenciado ainda estava vazia. Isso não propaga credenciais aos agentes, nem comprova restore ou habilita deploy.
