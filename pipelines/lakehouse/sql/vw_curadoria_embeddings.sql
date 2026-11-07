-- ============================================================================
-- biolaw-automation-prd.biolaw_lakehouse.vw_curadoria_embeddings
-- ============================================================================
-- View analítica para unificação dos metadados de catálogo do Lakehouse com
-- as representações vetoriais geradas pelo modelo text-multilingual-embedding-002
-- no Vertex AI.
-- ============================================================================

CREATE OR REPLACE VIEW `biolaw-automation-prd.biolaw_lakehouse.vw_curadoria_embeddings` AS
SELECT
    c.sha256,
    c.file_name,
    c.relative_path,
    c.size_bytes,
    c.extension,
    c.mime_type,
    c.source_tag,
    c.empreendimento,
    c.condicionante,
    c.target_gcs_uri,
    c.ingested_at,
    c.is_deduplicated,
    e.text_content,
    e.ml_generate_embedding_result AS embedding_vector
FROM `biolaw-automation-prd.biolaw_lakehouse.catalogo_ingestao_pilot` c
LEFT JOIN `biolaw-automation-prd.biolaw_lakehouse.acervo_embeddings` e
    ON c.sha256 = e.sha256;
