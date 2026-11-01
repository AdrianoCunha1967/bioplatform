# Context7 — política de qualidade das fontes

Aplicada ao Codex deste projeto em 2026-10-26, após a retrospectiva autorizada pelo proprietário. Context7 continua primário para documentação técnica. Cada resultado precisa responder à pergunta, vir do mantenedor adequado e ser compatível com a versão em uso; esses três critérios são independentes.

## Seleção e consultas

Resolver o ID da biblioteca antes de query-docs, salvo ID fornecido explicitamente pelo proprietário. Os candidatos abaixo são preferências já identificadas, não uma lista imutável nem autorização para pular a resolução exigida pela ferramenta. Conferir a origem de cada trecho: um site oficial indexado sob `/websites/` pode ser mais pertinente que o repositório de implementação.

| Produto | Candidato identificado | Conferência de procedência/adequação |
|---|---|---|
| Context7 | `/upstash/context7` | Repositório upstash/context7 e documentação context7.com |
| Codex | `/openai/codex` | CLI pela documentação oficial OpenAI; SDK, proxy e app-server não respondem automaticamente a dúvidas de codex exec |
| tmux | `/tmux/tmux` | Manual/wiki oficiais e ajuda da versão instalada; main pode conter opções posteriores |
| python-docx | `/websites/python-docx_readthedocs_io_en` | python-docx.readthedocs.io e projeto python-openxml/python-docx |
| openpyxl | `/websites/openpyxl_readthedocs_io_en_stable` | openpyxl.readthedocs.io; fórmulas armazenadas não provam cálculo |
| ReportLab | `/websites/reportlab` | docs.reportlab.com e versão fixada no lock |
| Node.js | ID retornado para a linha instalada | Preferir documentação oficial da linha; não trocar Node 20 por exemplos exclusivos de outra versão |

- Escolher por identidade do mantenedor e pertinência; reputação, benchmark e contagem de exemplos só auxiliam. Não escolher um wrapper por ter nota superior ao projeto oficial.
- Fixar a versão quando disponível e conferir a origem retornada. Sem correspondência, marcar documentação geral/versão não comprovada e confirmar na ajuda, manual ou fonte da release instalada. Nunca inventar um ID de versão.
- Consultar um único conceito, informando comando/API, interface e ambiente relevantes. Usar `language` apenas quando exposto pela ferramenta e aplicável; a interface direta observada o oferece, mas o conector da sessão pode não oferecê-lo.
- Uma consulta inicial e no máximo uma reformulação por dúvida; respeitar o teto de três chamadas de cada ferramenta por pergunta e envelopes menores. O pacote histórico de uma resolve-library-id e uma query-docs não é ampliado por esta política.
- Se o resultado continuar inadequado, ir à página oficial direta ou à ajuda instalada, dentro das ferramentas autorizadas. Se a rota de fallback não estiver permitida, parar essa consulta com lacuna explícita.
- Aproveitar somente trechos que sustentem diretamente a afirmação. Um resultado sobre API C não comprova flags de pkill; resposta de SDK não comprova opção do CLI. Não preencher a lacuna por inferência silenciosa.

Para Hostinger, usar a documentação oficial do provedor e o estado do hPanel/host; para permissões, sandbox e cancelamento, confirmar com teste discriminante na versão efetiva. Consultas recebem apenas termos técnicos públicos.

## Configuração e prova

O Codex Windows limita explicitamente `mcp_servers.context7.enabled_tools` a `resolve-library-id` e `query-docs`. Endpoint e referência de autenticação existentes são preservados. Timeouts não foram alterados: não resolvem a qualidade das fontes. O MCP disponível não expõe `officialOnly`, domínio permitido ou reputação mínima; não adicionar essas chaves nem tratar a política do agente como enforcement do servidor.

As instruções globais ficam em `C:/Users/gscun/.codex/AGENTS.md`; o AGENTS deste repositório aponta para esta política. Novas execuções remotas devem incorporar as regras nas instruções fechadas e registrar seus hashes. Esta alteração não muda os prompts congelados, os recibos históricos, os limites de inferência ou a configuração remota.

Uma consulta manual pode comprovar disponibilidade e procedência de um retorno. Não comprova carregamento automático das novas instruções por uma engine nem filtragem obrigatória pelo servidor. Sessões já abertas podem manter a configuração de ferramentas anterior até recarga ou nova sessão; não interromper trabalho ativo para forçar isso.

Para cada decisão, registrar biblioteca, versão alvo, URL realmente retornada, pertinência, confirmação local quando necessária e eventual fallback. Reusar respostas públicas recentes enquanto produto/versão e pergunta forem os mesmos, evitando repetir resolução e pesquisa sem necessidade.

## Reversão e referências

Reverter somente a linha `enabled_tools` acrescentada ao bloco Context7 e as seções/referências desta política, depois de comparar o estado corrente. Não restaurar um config.toml inteiro sobre mudanças posteriores. Nenhuma skill/plugin foi alterada e não há cópia de credenciais neste pacote.

- [Contrato MCP oficial](https://github.com/upstash/context7/blob/master/docs/resources/all-clients.mdx)
- [API e boas práticas](https://context7.com/docs/api-guide)
- [Execução não interativa Codex](https://developers.openai.com/codex/noninteractive)
