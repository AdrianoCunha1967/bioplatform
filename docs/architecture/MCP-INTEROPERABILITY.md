# Protocolo MCP (Model Context Protocol) e Interoperabilidade Multiagente

## 1. Princípios de Interoperabilidade e Zero Atrito
A arquitetura de agentes da **BioPlatform_** adota o **Model Context Protocol (MCP)** como o barramento universal de ferramentas para Claude Code, OpenAI Codex, Gemini CLI e Paperclip.

### Diretrizes de Segurança Inegociáveis
1. **Sem Execução de SQL Arbitrário**: Nenhuma ferramenta MCP expõe `run_query` ou `execute_sql`. Todas as operações de banco são parametrizadas e utilizam exclusivamente views analíticas do schema `semantic` ou funções com `SECURITY INVOKER`.
2. **Isolamento de Portas e Tenants**:
   - A porta `54329` pertence ao rootless dockerd do usuário `aiops` e nunca deve ser acessada.
   - O MCP Toolbox conecta-se exclusivamente em `127.0.0.1:54330` na base `bioplatform_semantic`.
   - As consultas operam sob roles segregadas (`ro_cliente_eolica_rs`, `ro_cliente_pch_rs`, `ro_interno_auditoria`), respeitando estritamente o Row-Level Security (RLS).
3. **Imutabilidade e Deduplicação no Lakehouse**:
   - Agentes que produzem ou ingerem dados referenciam arquivos unicamente pelo hash SHA-256 e pelo catálogo do BigQuery (`biolaw_lakehouse.catalogo_ingestao_pilot`).

---

## 2. Mapa de Conexões e Ferramentas

```mermaid
flowchart LR
    subgraph Agentes IA
        Claude["Claude Code"]
        Codex["OpenAI Codex"]
        Gemini["Gemini CLI"]
        Paperclip["Paperclip Agents (BioZero, etc.)"]
    end

    subgraph Barramento MCP
        Toolbox["Google GenAI MCP Toolbox<br>(eolica-rs.tools.yaml)"]
    end

    subgraph Armazenamento e Banco
        PG["PostgreSQL 17 + pgvector<br>(127.0.0.1:54330)"]
        BQ["BigQuery<br>(biolaw_lakehouse)"]
        GCS["Cloud Storage<br>(gs://biolaw-acervo-lake-prd)"]
    end

    Claude --> Toolbox
    Codex --> Toolbox
    Gemini --> Toolbox
    Paperclip --> Toolbox
    Toolbox -->|Role ro_cliente_*| PG
    Agentes IA -->|ADC / SA Impersonada| BQ
    Agentes IA -->|if_generation_match=0| GCS
```

---

## 3. Catálogo de Ferramentas Expostas ao Agente
- `listar_condicionantes_projeto`: Consulta condicionantes e prazos do empreendimento.
- `buscar_evidencias_por_termo`: Busca textual rápida no acervo curado.
- `buscar_acervo_hibrido`: Busca combinada (full-text PT-BR + vetores `halfvec(768)` com HNSW).
- `listar_itens_pendentes_validacao_humana`: Identifica lacunas documentais que requerem parecer técnico.
