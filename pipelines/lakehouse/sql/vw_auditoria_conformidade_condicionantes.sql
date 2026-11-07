-- ============================================================================
-- biolaw-automation-prd.biolaw_lakehouse.vw_auditoria_conformidade_condicionantes
-- ============================================================================
-- View analítica para auditoria de conformidade das condicionantes ambientais.
-- Cruza as obrigações ambientais com os objetos ingeridos e evidências catalogadas.
-- ============================================================================

CREATE OR REPLACE VIEW `biolaw-automation-prd.biolaw_lakehouse.vw_auditoria_conformidade_condicionantes` AS
WITH base_condicionantes AS (
    SELECT
        c.codigo_condicionante,
        c.descricao,
        c.orgao_emissor,
        c.numero_licenca,
        c.fase_licenciamento,
        c.status_cumprimento,
        c.prazo_vencimento,
        e.codigo_empreendimento,
        e.nome AS nome_empreendimento,
        e.setor,
        e.estado
    FROM
        `biolaw-automation-prd.biolaw_lakehouse.condicionantes` AS c
    LEFT JOIN
        `biolaw-automation-prd.biolaw_lakehouse.empreendimentos` AS e
        ON c.codigo_empreendimento = e.codigo_empreendimento
),
evidencias_agrupadas AS (
    SELECT
        condicionante,
        empreendimento,
        COUNT(DISTINCT sha256) AS total_evidencias_unicas,
        COUNT(1) AS total_registros_vinculados,
        SUM(size_bytes) AS volume_bytes_evidencias,
        MAX(ingested_at) AS ultima_ingestao_at,
        ARRAY_AGG(STRUCT(sha256, file_name, target_gcs_uri, ingested_at) ORDER BY ingested_at DESC LIMIT 5) AS amostra_evidencias
    FROM
        `biolaw-automation-prd.biolaw_lakehouse.catalogo_ingestao_pilot`
    GROUP BY
        condicionante,
        empreendimento
)
SELECT
    bc.codigo_empreendimento,
    bc.nome_empreendimento,
    bc.setor,
    bc.estado,
    bc.codigo_condicionante,
    bc.descricao AS descricao_condicionante,
    bc.orgao_emissor,
    bc.numero_licenca,
    bc.fase_licenciamento,
    bc.status_cumprimento,
    bc.prazo_vencimento,
    COALESCE(ev.total_evidencias_unicas, 0) AS total_evidencias_unicas,
    COALESCE(ev.total_registros_vinculados, 0) AS total_registros_vinculados,
    COALESCE(ev.volume_bytes_evidencias, 0) AS volume_bytes_evidencias,
    ev.ultima_ingestao_at,
    ev.amostra_evidencias,
    CASE
        WHEN COALESCE(ev.total_evidencias_unicas, 0) > 0 THEN 'DOCUMENTADA'
        ELSE 'PENDENTE_DE_EVIDENCIAS'
    END AS status_auditoria_documental
FROM
    base_condicionantes AS bc
LEFT JOIN
    evidencias_agrupadas AS ev
    ON bc.codigo_condicionante = ev.condicionante
    AND bc.codigo_empreendimento = ev.empreendimento;
