# Ownership dos sistemas

Este é o desenho-alvo do Master M1. Todas as relações entre sistemas em architecture.mmd são propostas, sem prova de vínculo funcional ou credenciamento. O M00 qualifica somente a execução Codex atual na VPS; a origem do serviço Paperclip ainda não está associada à VPS.

| Sistema | Objeto canônico e autoridade | Projeção e fronteira |
|---|---|---|
| Paperclip | tarefa de agente, execução, decisão de ferramenta e resultado | Recibos e resumo no Linear; término técnico não concede aceite humano. BioZero coordena negócio; Bio_Setup propõe análise técnica. |
| Linear, após qualificação | escopo, prioridade, prazo, responsável humano, marcos e aceite do projeto | Pacotes associados no Paperclip e agenda aprovada; não é segundo executor. Se indisponível, fila Paperclip provisória com migração explícita. |
| ERPNext, após homologação | lançamentos, recebíveis, obrigações, saldos e conciliação | Painéis e exceções no Paperclip; profissional responsável valida regras e fechamento. Rascunho não autoriza pagamento ou emissão. |
| Google Drive, pasta/conta autorizada | originais, revisões e saída corporativa aprovada | Catálogo, texto extraído e busca com ACL, tenant e versão; revogação invalida derivados afetados. Serviços existentes devem ser inventariados antes de adicionar outro. |
| n8n + registro persistente do procedimento | integração determinística, tentativa e reconciliação | Recibo correlacionado no Paperclip; banco de integração separado do schema Paperclip/financeiro; sem produtor duplicado no corte. |
| Outlook + provedor real a qualificar | experiência principal de e-mail e calendário; o provedor guarda mensagem e compromisso com participantes | Prazo de projeto vem do Linear; convite não muda o prazo silenciosamente. Outlook não comprova Microsoft 365/Graph. Nenhum MX, conta ou envio ativado. |
| GitHub master/base | código, procedimentos, configurações sem segredos, manifests e diagramas | Release revisada no host qualificado; GitHub não hospeda automaticamente o runtime. |
| Provedor fiscal/bancário qualificado | emissão/cobrança/transação externa | Identificador e estado reconciliados no ERP. Sem emissor alternativo automático após resultado desconhecido. |

Preservar IDs nativos e tabela de correlação com tenant, revisão e operação; não usar título como identidade. Eventos persistidos e outbox pertencem aos futuros contratos M06A, que não foram implementados aqui. A migração não transfere autenticação, autoridade financeira nem direitos sobre fontes.
