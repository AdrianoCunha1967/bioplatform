-- ============================================================================
-- biolaw-automation-prd.biolaw_lakehouse.vw_catalogo_deduplicacao_metricas
-- ============================================================================
-- View analítica para monitoramento de taxas de deduplicação física e lógica,
-- economia de armazenamento no Cloud Storage e distribuição por tipo de arquivo.
-- ============================================================================

CREATE OR REPLACE VIEW `biolaw-automation-prd.biolaw_lakehouse.vw_catalogo_deduplicacao_metricas` AS
WITH metricas_gerais AS (
    SELECT
        COUNT(1) AS total_referencias_catalogadas,
        COUNT(DISTINCT sha256) AS total_objetos_unicos_fisicos,
        COUNT(1) - COUNT(DISTINCT sha256) AS total_referencias_deduplicadas,
        SUM(size_bytes) AS volume_total_referenciado_bytes,
        (
            SELECT SUM(size_bytes)
            FROM (
                SELECT sha256, ANY_VALUE(size_bytes) AS size_bytes
                FROM `biolaw-automation-prd.biolaw_lakehouse.catalogo_ingestao_pilot`
                GROUP BY sha256
            )
        ) AS volume_real_armazenado_bytes,
        COUNT(DISTINCT empreendimento) AS total_empreendimentos_atendidos,
        COUNT(DISTINCT condicionante) AS total_condicionantes_atendidas
    FROM
        `biolaw-automation-prd.biolaw_lakehouse.catalogo_ingestao_pilot`
)
SELECT
    mg.total_referencias_catalogadas,
    mg.total_objetos_unicos_fisicos,
    mg.total_referencias_deduplicadas,
    ROUND(SAFE_DIVIDE(mg.total_referencias_deduplicadas, mg.total_referencias_catalogadas) * 100, 2) AS taxa_deduplicacao_pct,
    mg.volume_total_referenciado_bytes,
    mg.volume_real_armazenado_bytes,
    mg.volume_total_referenciado_bytes - mg.volume_real_armazenado_bytes AS economia_armazenamento_bytes,
    ROUND(SAFE_DIVIDE(
        mg.volume_total_referenciado_bytes - mg.volume_real_armazenado_bytes,
        mg.volume_total_referenciado_bytes
    ) * 100, 2) AS economia_armazenamento_pct,
    mg.total_empreendimentos_atendidos,
    mg.total_condicionantes_atendidas,
    CURRENT_TIMESTAMP() AS calculada_em
FROM
    metricas_gerais AS mg;
