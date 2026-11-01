# Repositório BioPlatform — preparação inicial

Em 1º/11/2026 foi criado o repositório privado `gscunha-22/bioplatform`. Esta árvore candidata parte do manifesto local M10/M11 de 31/10; esse manifesto e `STATUS.json` são registros históricos da origem e seus campos de remote/commit não descrevem a configuração desta cópia.

O conjunto inicial reúne contratos e testes sintéticos de documentos, integração comum, Linear e comunicação, junto aos limites e à arquitetura. A presença desses arquivos não demonstra implantação, acesso dos agentes, recuperação do Paperclip nem operação financeira real. Os projetos existentes `ai-engineering-hostinger`, `copiloto-ambiental-platform` e o fork público do Paperclip preservam seus históricos e funções próprios.

O preparo verificou os hashes da cópia, executou a suíte sintética e varreu segredos antes da publicação. Mudanças posteriores exigem nova verificação. Credenciais, dados reais de clientes, backups, arquivos de áudio/PDF e estado de runtime não entram no repositório.

Os commits devem ser assinados pela identidade legítima e verificados; GitHub não recebe deploy automático por simples push. As permissões e a conexão do Paperclip exigem confirmação no próprio runtime após os gates de recuperação e política correspondentes.

## Inspeção documental M06

O Master incorporou e teve aceita em revisão offline uma interface `inspect_document` que verifica metadados e dependências sem baixar conteúdo nem conceder acesso. A inspeção atualiza o estado observado da instância e pode invalidar derivados ao detectar alterações ou perda de acesso. A versão posterior também corrige a invalidação indevida ao recusar pastas inalteradas e trata falhas de mídia por atalhos, invalidando o alvo de forma conservadora. Nesta cópia estão os sete arquivos de origem aprovados e os manifestos históricos das duas etapas; esses manifestos não validam esta árvore GitHub, cujos arquivos `README.md` e `AGENTS.md` são próprios. O texto sobre revisão pendente no documento de arquitetura e no primeiro manifesto foi escrito antes do aceite offline posterior.

A suíte de testes usa provedores sintéticos. Identidade dos consumidores, política por projeto, persistência e revogação, integração do broker, comportamento do Drive real e os efeitos M06A continuam pendentes de qualificação. A publicação deste código não ativa serviços nem configura o Paperclip ou o n8n.

## Pastas de projeto dentro da raiz canônica

O Master aceitou offline o suporte a sub-raízes de projeto com checagem da cadeia até a raiz canônica. A suíte do pacote passou em 226 testes sintéticos. Uma política sem sub-raízes não restringe o acesso a uma pasta de projeto, e as verificações sequenciais não constituem uma transação atômica no Drive. A nova ordenação da lista externa de permissões depende de qualificação no provedor e pode mudar hashes anteriores, exigindo recaptura ou migração revisada. O manifesto `M06-NESTED-OFFLINE-20261101.json` é um registro histórico do Master, não um manifesto desta árvore GitHub. A redação da arquitetura sobre proposta anterior à integração antecede o aceite offline. A proteção experimental de atalhos do broker foi testada separadamente e não está integrada ao serviço.
