# Data Lakehouse Multimodal — Pipeline de Ingestão e Auditoria (Biolaw)

## 1. Visão Geral e Arquitetura

O pipeline do Data Lakehouse da **BioPlatform_** implementa uma camada de ingestão streaming, determinística, imutável e idempotente sobre o acervo técnico e ambiental da Biolaw.

### Topologia Canônica no Google Cloud Platform (`biolaw-automation-prd`)
- **Região**: `southamerica-east1` (São Paulo)
- **Bucket de Armazenamento**: `gs://biolaw-acervo-lake-prd/by-sha256/`
  - Partição determinística por SHA-256 do arquivo.
  - Imutabilidade garantida com `if_generation_match=0`.
  - UBLA (*Uniform Bucket-Level Access*) ativado e Prevenção de Acesso Público forçada.
- **Dataset no BigQuery**: `biolaw-automation-prd.biolaw_lakehouse`
  - **Tabela de Catálogo**: `catalogo_ingestao_pilot`
  - **Views Analíticas**:
    - `vw_auditoria_conformidade_condicionantes`: Cruzamento automatizado de obrigações de licença ambiental com evidências anexadas.
    - `vw_catalogo_deduplicacao_metricas`: Monitoramento em tempo real de taxas de deduplicação física/lógica e economia de storage.

---

## 2. Instruções de Execução na VPS (`srv2094389`)

### Pré-requisitos
- Executar sob o usuário de serviço `biodev` em `/home/biodev/workspace/bioplatform`.
- Venv com as dependências do Lakehouse: `/home/biodev/workspace/bioplatform/.venv-lakehouse/bin/python`.
- ADC configurado e válido (conta `cdomacedo@gmail.com` ou impersonação de `biolaw-drive-reader`).

### Disparo da Onda 1 de Ingestão
```bash
cd /home/biodev/workspace/bioplatform/pipelines/lakehouse

/home/biodev/workspace/bioplatform/.venv-lakehouse/bin/python ingestor_acervo_lakehouse.py \
  --path /home/biodev/workspace/bioplatform/dados-acervo/BIOLAW_MasterSetup2 \
  --source-tag gdrive_biolaw_mastersetup2 \
  --empreendimento EOL-RS-002 \
  --condicionante COND-ESP-01 \
  --limit 150
```

### Validação Determinística de Provas
```bash
# 1. Checagem de incremento do catálogo (Piso >= 100) -> Saída: CATALOGO_INCREMENTADO_OK
/home/biodev/workspace/bioplatform/.venv-lakehouse/bin/python .claude/goals/check_catalogo_count.py

# 2. Verificação independente de conformidade -> Saída: VERIFICACAO_PASSOU
/home/biodev/workspace/bioplatform/.venv-lakehouse/bin/python .claude/goals/biolaw-lakehouse-onda1-verify.py
```

---

## 3. Guard-rails Operacionais
1. **Custo Incremental Zero**: Não execute scans de tabela inteira no BigQuery sem particionamento. O ingestor processa em lotes e não reinsere duplicatas físicas.
2. **Imutabilidade**: O upload para o GCS sempre envia `if_generation_match=0`. Se o objeto já existir com o mesmo SHA-256, o Cloud Storage retorna status 412 (Precondition Failed), que é tratado como sucesso idempotente.
3. **Isolamento de Portas**: Não conecte serviços do Lakehouse à porta `54329` da VPS (pertencente ao rootless dockerd de `aiops`). O banco semântico roda exclusivamente na porta `54330`.
