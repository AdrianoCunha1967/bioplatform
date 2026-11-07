# Contrato de Integração n8n — BioPlatform_ Lakehouse & Multi-Agent Bus

**Status**: Aprovado para Implementação  
**Data**: 06 de Novembro de 2026  
**Versão**: 1.0.0  
**Autoridade**: BioPlatform Architecture Council / Antigravity

---

## 1. Contexto e Descoberta de Topologia

O diagnóstico de infraestrutura e a inspeção das evidências da BioPlatform_ identificaram a topologia operacional do n8n:

1. **Instância Operacional Principal**:
   - **Host**: `gavi22.app.n8n.cloud`
   - **DNS Alias**: `n8n` na zona DNS do domínio aponta para a CDN Hostinger vinculada ao stack Paperclip/n8n.
   - **Workflows Ativos**: 32 workflows inventariados no backup canônico (`n8n-workflows-2026-10-31_0300.json`), incluindo:
     - `3rinE72XzoqIjEvz`: **GROKBOT - Email Command Center** (Ativo)
     - `aL37J7eYs7Prhw0T`: **GROKBOT - Gemini Agent & CLI Gateway** (Ativo, rota `/webhook/grokbot-gemini-agent`)
     - `Sf4QVEs5Ye74Qu4t`: **GROKBOT - Backup diário dos workflows** (Ativo, salva no Drive `1_H3B_pINSGxi5wNlzbISOJyR9fJNaFs2`)
     - `Mx5KBcdiv76rv3f7`: **GAVIAO V2 Modular Echo r1** (Rota `/webhook/gaviao-v2-synthetic-echo-r1`)
     - `gaviao.research-short` / `gaviao.research-long`: Projetores de pesquisa com chave `X-Gaviao-V2-Bridge`.
   - **GCP IAM**: Service Account `n8n-worker@biolaw-automation-prd.iam.gserviceaccount.com` criada no projeto `biolaw-automation-prd`.

2. **Topologia na VPS Hostinger (`srv2094389`)**:
   - **Porta 54329 (Intocável)**: Pertence exclusivamente ao dockerd rootless do usuário `aiops`. Sob nenhuma circunstância o n8n ou qualquer outro serviço deve ser vinculado à porta 54329.
   - **Porta 54330**: Banco quente PostgreSQL 17 + pgvector (`bioplatform_semantic`), usuário `biodev`.
   - **Porta 8088**: Servidor MCP Dual-Mode (`lakehouse_mcp_server.py`) operando em stdio e SSE/HTTP (`http://127.0.0.1:8088/mcp`).
   - **Porta 5678 (Instância Local Opcional)**: Caso seja provisionado container self-hosted local do n8n na VPS, deve vincular-se estritamente a `127.0.0.1:5678` (loopback apenas, nunca `0.0.0.0`).

---

## 2. Princípios de Segurança e Boas Práticas (Não Negociáveis)

Seguindo as diretrizes do repositório oficial `gscunha-22/n8n-skills` e a arquitetura BioPlatform_:

1. **Higiene Absoluta de Segredos**:
   - Nenhuma API key, token de webhook ou senha de banco de dados pode ser commitada no git ou impressa em logs/tracebacks.
   - Variáveis sensíveis: `BIOPLATFORM_N8N_WEBHOOK_URL`, `BIOPLATFORM_N8N_WEBHOOK_SECRET`, `N8N_ENCRYPTION_KEY`.
2. **Sem Execução de SQL Arbitrária pelo n8n**:
   - O n8n **nunca** recebe credenciais de superusuário (`biodev_admin`).
   - Conexões ao PostgreSQL na porta 54330 ocorrem unicamente via role restrita `ro_n8n_integrator`, com acesso exclusivo de `SELECT` em views auditadas e tabelas de integração, com RLS forçado.
   - Consultas analíticas e semânticas complexas devem ser feitas via **MCP Server** (`http://127.0.0.1:8088/mcp`), consumindo ferramentas tipadas com validação de esquema JSON-RPC 2.0.
3. **Orçamento Temporal e Prazos Estritos**:
   - Timeout de conexão: **8 segundos** (baseado no relatório `n8n-report.json`).
   - Timeout de execução (deadline): **25 segundos**.
   - Backoff exponencial com jitter em caso de falha transitória (máximo 3 tentativas).
4. **Idempotência e Assinatura Criptográfica**:
   - Toda notificação despachada pela BioPlatform_ para o n8n inclui:
     - Header `X-BioPlatform-Signature`: Assinatura HMAC-SHA256 gerada a partir do payload JSON e segredo compartilhado.
     - Header `X-BioPlatform-Event-ID`: ID único de evento (`evt_<hash>`) para deduplicação no n8n.
     - Header `X-BioPlatform-Timestamp`: ISO 8601 UTC timestamp para rejeição de requisições defasadas (> 5 minutos).

---

## 3. Especificação do Payload de Despacho (BioPlatform -> n8n)

### 3.1 Cabeçalhos HTTP
```http
POST /webhook/bioplatform-events HTTP/1.1
Host: gavi22.app.n8n.cloud
Content-Type: application/json
User-Agent: BioPlatform-n8n-Bridge/1.0
X-BioPlatform-Signature: sha256=4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8eef00112233445566778899
X-BioPlatform-Event-ID: evt_0a9b8c7d6e5f
X-BioPlatform-Timestamp: 2026-11-06T18:30:00Z
```

### 3.2 Esquema do Corpo (JSON)
```json
{
  "event_id": "evt_0a9b8c7d6e5f",
  "event_type": "LAKEHOUSE_INGESTION_COMPLETED",
  "severity": "INFO",
  "timestamp_utc": "2026-11-06T18:30:00Z",
  "empreendimento": "EOL-RS-002",
  "payload": {
    "total_processados": 100,
    "sha256_catalogo": "gs://biolaw-acervo-lake-prd/by-sha256/...",
    "views_atualizadas": ["vw_auditoria_conformidade_condicionantes"]
  }
}
```

---

## 4. Integração n8n -> BioPlatform MCP

Para automações visuais no n8n que necessitem interagir com o Data Lakehouse:
1. O nó `HTTP Request` ou nó nativo MCP do n8n aponta para:
   - Endpoint: `http://127.0.0.1:8088/mcp`
   - Método: `POST`
   - Payload JSON-RPC 2.0 padrão:
     ```json
     {
       "jsonrpc": "2.0",
       "method": "tools/call",
       "params": {
         "name": "consultar_catalogo",
         "arguments": {
           "empreendimento": "EOL-RS-002",
           "limit": 5
         }
       },
       "id": "n8n-req-001"
     }
     ```
2. Ferramentas autorizadas no MCP Server:
   - `consultar_catalogo`: Consulta metadados de arquivos ingeridos.
   - `consultar_conformidade`: Consulta pendências e conformidade de condicionantes ambientais.
   - `consultar_metricas_dedup`: Consulta taxas de deduplicação e integridade SHA-256.
   - `buscar_trechos_semanticos`: Realiza busca vetorial HNSW segura por similaridade de cosseno.

---

## 5. Matriz de Papéis PostgreSQL (`ro_n8n_integrator`)

| Objeto | Tipo | Permissão | Justificativa |
|---|---|---|---|
| `bioplatform_semantic` | Banco | CONNECT | Acesso ao banco quente na porta 54330 |
| `rag.curadoria_embeddings` | Tabela | SELECT | Leitura de trechos curados e embeddings para projeção |
| `rag.vw_auditoria_conformidade` | View | SELECT | Leitura de auditoria de condicionantes ambientais |
| `rag.vw_catalogo_deduplicacao` | View | SELECT | Leitura de métricas de deduplicação |
| Esquema `public` / DDL / INSERT / UPDATE / DELETE | Qualquer | REVOGADO | Princípio de privilégio mínimo e integridade transacional |
