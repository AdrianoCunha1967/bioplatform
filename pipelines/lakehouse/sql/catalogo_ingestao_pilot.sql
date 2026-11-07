-- ============================================================================
-- biolaw-automation-prd.biolaw_lakehouse.catalogo_ingestao_pilot
-- ============================================================================
-- Tabela canônica de catalogação de objetos ingeridos no Data Lakehouse.
-- Particionada por data de ingestão e clusterizada por empreendimento/condicionante.
-- ============================================================================

CREATE TABLE IF NOT EXISTS `biolaw-automation-prd.biolaw_lakehouse.catalogo_ingestao_pilot` (
    sha256 STRING NOT NULL OPTIONS(description="Hash SHA-256 canônico do conteúdo"),
    target_gcs_uri STRING NOT NULL OPTIONS(description="URI de armazenamento imutável no GCS"),
    file_name STRING NOT NULL OPTIONS(description="Nome original do arquivo"),
    relative_path STRING NOT NULL OPTIONS(description="Caminho relativo na pasta de origem"),
    size_bytes INT64 NOT NULL OPTIONS(description="Tamanho do arquivo em bytes"),
    extension STRING OPTIONS(description="Extensão do arquivo"),
    mime_type STRING OPTIONS(description="Tipo MIME inferido ou especificado"),
    source_tag STRING NOT NULL OPTIONS(description="Tag de identificação da fonte/acervo"),
    empreendimento STRING NOT NULL OPTIONS(description="Código do empreendimento vinculado"),
    condicionante STRING NOT NULL OPTIONS(description="Código da condicionante vinculada"),
    ingested_at TIMESTAMP NOT NULL OPTIONS(description="Timestamp UTC da ingestão"),
    is_deduplicated BOOLEAN NOT NULL OPTIONS(description="Indica se é duplicata lógica no lote"),
    upload_status STRING NOT NULL OPTIONS(description="Status da operação no Cloud Storage"),
    bq_status STRING OPTIONS(description="Status do registro no BigQuery")
)
PARTITION BY DATE(ingested_at)
CLUSTER BY empreendimento, condicionante, sha256;
