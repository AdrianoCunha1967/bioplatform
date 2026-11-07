# Contrato do Data Lakehouse Multimodal — Streaming e Deduplicação SHA-256

## 1. Identificação e Propósito
Este contrato formaliza as regras de custódia, ingestão, cálculo de integridade criptográfica, armazenamento imutável e catalogação analítica dos ativos do Data Lakehouse da **BioPlatform_** no Google Cloud Platform.

- **Projeto GCP**: `biolaw-automation-prd` (Nº `394131459212`)
- **Região Canônica**: `southamerica-east1`
- **Bucket**: `gs://biolaw-acervo-lake-prd`
- **Prefixo Canônico**: `by-sha256/`
- **Dataset BigQuery**: `biolaw_lakehouse`
- **Tabela de Catálogo**: `catalogo_ingestao_pilot`

---

## 2. Invariantes de Dados e Imutabilidade
1. **Identificador Primário Universal (SHA-256)**:
   - Todo arquivo ingerido é identificado unicamente pelo hash SHA-256 de seu conteúdo binário (64 caracteres hexadecimais em minúsculo).
   - O cálculo é feito via streaming com buffer de 64 KB, evitando carregamento do arquivo completo na memória.
2. **URI Canônica de Armazenamento**:
   - `gs://biolaw-acervo-lake-prd/by-sha256/{sha256}{ext}`
   - Onde `{sha256}` é o hash do arquivo e `{ext}` é a extensão original em minúsculo (ex.: `.pdf`, `.docx`, `.xlsx`).
3. **Prevenção de Sobrescrita e Deduplicação Física (`if_generation_match=0`)**:
   - O upload no Cloud Storage DEVE especificar o cabeçalho de precondição `if_generation_match=0`.
   - Se o objeto com o mesmo hash já existir, a operação é rejeitada pelo GCS com HTTP 412 (Precondition Failed).
   - O ingestor captura o código 412 e marca o status como `ALREADY_EXISTS_IN_GCS`, garantindo idempotência e custo zero de re-upload.
4. **Deduplicação Lógica com Rastreabilidade**:
   - Arquivos com conteúdos idênticos vinculados a diferentes empreendimentos ou condicionantes são armazenados apenas UMA vez no Cloud Storage, mas recebem múltiplos registros no BigQuery para manter a rastreabilidade total de conformidade ambiental.
5. **Pegada de Disco Zero na VPS (Zero Disk Footprint)**:
   - Os arquivos brutos dos Golden Sets (totalizando ~6.4 GB e 2.917 itens) residem exclusivamente na pasta canônica do Google Drive (`Acervo_Golden_Sets_Canonico`, ID `11JPJYLcwp8ZD90WZskg0QjaWHR1rBEAy`).
   - A ingestão a partir da VPS realiza streaming direto via buffer em memória de 64 KB (`MediaIoBaseDownload` -> hash SHA-256 em memória -> upload direto para GCS).
   - Nenhum byte de acervo bruto é gravado no disco rígido da VPS, prevenindo esgotamento de storage local.

---

## 3. Estrutura do Registro de Ingestão (Catálogo BigQuery)
| Campo | Tipo | Descrição |
|---|---|---|
| `sha256` | STRING (64 hex) | Hash SHA-256 do arquivo |
| `target_gcs_uri` | STRING | URI canônica no Cloud Storage |
| `file_name` | STRING | Nome original do arquivo coletado |
| `relative_path` | STRING | Caminho relativo na pasta de origem |
| `size_bytes` | INT64 | Tamanho exato em bytes |
| `extension` | STRING | Extensão do arquivo |
| `mime_type` | STRING | Tipo MIME inferido |
| `source_tag` | STRING | Tag da fonte de origem (ex.: `gdrive_biolaw_mastersetup2`) |
| `empreendimento` | STRING | Identificador do empreendimento (ex.: `EOL-RS-002`) |
| `condicionante` | STRING | Identificador da condicionante (ex.: `COND-ESP-01`) |
| `ingested_at` | TIMESTAMP | Timestamp UTC da ingestão |
| `is_deduplicated` | BOOLEAN | Indica se já foi visto no mesmo lote |
| `upload_status` | STRING | Status no Storage (`UPLOADED`, `ALREADY_EXISTS_IN_GCS`, `DRY_RUN_OK`) |
| `bq_status` | STRING | Status no BigQuery (`BQ_INSERT_OK`) |
