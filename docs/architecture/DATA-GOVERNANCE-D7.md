# Política Canônica de Governança de Dados por Provedor de IA (Decisão D7)

## 1. Princípios Fundamentais
A **BioPlatform_** adota a segregação estrita de dados conforme a criticidade regulatória, ambiental e corporativa. Nenhuma credencial, documento bruto sem prévia sanitização ou chave de acesso trafega fora das camadas autorizadas.

---

## 2. Matriz Provedor de IA $\times$ Classe de Dados

| Provedor / Runtime | Ferramenta / Agente | Classes Autorizadas | Classes Proibidas | Finalidade Primária |
|---|---|---|---|---|
| **Google Cloud Platform** (southamerica-east1) | Vertex AI `text-multilingual-embedding-002`, BigQuery | Documentos do acervo ambiental, metadados FEPAM, vetores | Credenciais externas, chaves privadas | Ingestão, cálculo de embeddings e catálogo analítico do Lakehouse |
| **Anthropic** | Claude Code (VPS / Local) | Código-fonte, contratos, testes sintéticos, consultas semânticas MCP | Documentos confidenciais não anonimizados, segredos | Arquitetura, engenharia de software e orquestração |
| **OpenAI** | ChatGPT / Codex | Revisão de código, testes estáticos, documentação | Dados tributários, dados sensíveis de clientes | Revisão por pares e análise estática |
| **Hostinger VPS** (`srv2094389`) | Local Docker, PostgreSQL 17, MCP Toolbox (`biodev`) | Índices vetoriais, metadados curados, dados semânticos | Tráfego na porta 54329 (rootless dockerd de `aiops`) | Armazenamento local persistente e barramento de ferramentas MCP |

---

## 3. Diretrizes de Sanitização e Imutabilidade
1. **Identificadores Criptográficos Universais**:
   - Todo arquivo processado é referenciado unicamente pelo seu hash SHA-256 (64 hex).
2. **Zero Disk Footprint na VPS**:
   - O acervo bruto reside no Google Drive e no Cloud Storage (`by-sha256/`). A VPS manipula dados exclusivamente em streaming via buffer de 64 KB na memória RAM.
3. **Barramento MCP Seguro**:
   - Nenhuma ferramenta MCP expõe `run_query` ou execução de SQL arbitrário. Apenas consultas parametrizadas sob roles segregadas (`ro_cliente_eolica_rs`, `ro_cliente_pch_rs`, `ro_interno_auditoria`) com Row-Level Security ativo.
