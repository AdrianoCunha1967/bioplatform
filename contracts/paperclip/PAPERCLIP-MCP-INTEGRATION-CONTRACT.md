# Contrato de Integração Paperclip & Agentes Autônomos — Lakehouse MCP SSE

**Status**: Aprovado para Implementação  
**Data**: 07 de Novembro de 2026  
**Versão**: 1.0.0  
**Autoridade**: BioPlatform Architecture Council / Antigravity

---

## 1. Princípios de Governança e Fronteira de Execução

O **Paperclip** coordena tarefas, metas e orçamentos dos agentes de IA (BioZero, Codex, Claude Code, Antigravity e Gavillon). Para assegurar conformidade com `AGENTS.md` e a regra de privilégio mínimo:

1. **Zero SQL Arbitrário por Agentes**:
   - Nenhum agente do Paperclip tem permissão de executar SQL livre (`DROP`, `DELETE`, `ALTER`, `TRUNCATE`, ou `SELECT *` irrestrito) diretamente na base de dados.
   - Todo acesso ao acervo e às condicionantes deve ocorrer exclusivamente através das ferramentas tipadas do **Lakehouse MCP Server** via JSON-RPC 2.0.
2. **Isolamento Estrito de Portas**:
   - **Porta 8088 (127.0.0.1)**: Interface autorizada para chamadas MCP via SSE/HTTP (`http://127.0.0.1:8088/mcp`).
   - **Porta 54330 (127.0.0.1)**: Banco PostgreSQL 17 + pgvector (`bioplatform_semantic`), acessado pelo MCP sob roles restritas (`ro_cliente_eolica_rs`, `ro_cliente_pch_rs`, `ro_interno_auditoria`).
   - **Porta 54329 (aiops dockerd)**: **ESTRITAMENTE PROIBIDA**. Nenhum agente, conector ou worker pode direcionar tráfego para a porta 54329.
3. **Orçamento Temporal (Timeouts)**:
   - Conexão e handshake MCP: máximo de **8 segundos**.
   - Deadline total por execução de ferramenta: máximo de **25 segundos**.
4. **Matriz de Ferramentas por Papel de Agente**:

| Agente | Perfil | Ferramentas Autorizadas | Restrições |
|---|---|---|---|
| **BioZero** | Coordenação & Negócio | `consultar_catalogo`, `consultar_conformidade`, `consultar_metricas_dedup` | Sem acesso a vetores brutos |
| **Bio_Setup** | Análise Técnica | `consultar_catalogo`, `consultar_conformidade`, `consultar_metricas_dedup` | Acesso de leitura FEPAM |
| **Codex** | Execução & Automação | Todas as 4 ferramentas, incluindo `buscar_trechos_semanticos` | Conexão local VPS |
| **Claude Code** | Engenharia & RAG | Todas as 4 ferramentas, incluindo `buscar_trechos_semanticos` | Conexão STDIO ou SSE |
| **Gavillon** | Pesquisa & Projeção | `consultar_catalogo`, `buscar_trechos_semanticos` | Somente leitura de trechos |

---

## 2. Especificação do Protocolo MCP JSON-RPC 2.0

### 2.1 Requisição de Chamada de Ferramenta
```http
POST /mcp HTTP/1.1
Host: 127.0.0.1:8088
Content-Type: application/json

{
  "jsonrpc": "2.0",
  "method": "tools/call",
  "params": {
    "name": "consultar_conformidade",
    "arguments": {
      "empreendimento": "EOL-RS-002"
    }
  },
  "id": "pc-task-bio68-001"
}
```

### 2.2 Resposta Estruturada de Sucesso
```json
{
  "jsonrpc": "2.0",
  "result": {
    "content": [
      {
        "type": "text",
        "text": "{\"status\": \"success\", \"empreendimento\": \"EOL-RS-002\", \"total_condicionantes\": 42, \"conformes\": 38, \"pendentes\": 4}"
      }
    ]
  },
  "id": "pc-task-bio68-001"
}
```

### 2.3 Resposta de Erro Tratado
```json
{
  "jsonrpc": "2.0",
  "error": {
    "code": -32602,
    "message": "Parâmetro inválido: empreendimento 'INVALID' não encontrado."
  },
  "id": "pc-task-bio68-001"
}
```
