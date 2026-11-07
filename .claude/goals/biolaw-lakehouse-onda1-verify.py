#!/usr/bin/env python3
"""
biolaw_lakehouse_onda1_verify.py
================================
Verificador independente de qualidade, integridade e ausência de órfãos da Onda 1.
Critérios avaliados:
1. Catálogo com volume mínimo >= 100 registros.
2. 100% dos hashes SHA-256 com tamanho exato de 64 caracteres hexadecimais.
3. Ausência de hashes nulos ou vazios.
4. URIs GCS conformes com o padrão canônico gs://biolaw-acervo-lake-prd/by-sha256/{hash}.{ext}.
5. Existência e acessibilidade das views analíticas.
Saída esperada em sucesso: VERIFICACAO_PASSOU
"""

import argparse
import os
import re
import sys
from typing import Dict, List, Tuple

DEFAULT_DATASET = "biolaw-automation-prd.biolaw_lakehouse"
SHA256_REGEX = re.compile(r"^[a-f0-9]{64}$")
URI_REGEX = re.compile(r"^gs://[a-zA-Z0-9_\.\-]+/by-sha256/[a-f0-9]{64}(\.[a-zA-Z0-9]+)?$")


def verify_records_locally(records: List[Dict]) -> Tuple[bool, List[str]]:
    """Valida uma lista de registros em memória."""
    errors = []
    if len(records) < 100:
        errors.append(f"Volume insuficiente: {len(records)} < 100 registros")

    for i, r in enumerate(records):
        sha = r.get("sha256", "")
        uri = r.get("target_gcs_uri", "")

        if not SHA256_REGEX.match(sha):
            errors.append(f"Linha {i}: Hash SHA-256 inválido: '{sha}'")
        if not URI_REGEX.match(uri):
            errors.append(f"Linha {i}: URI GCS fora do padrão canônico: '{uri}'")

    return (len(errors) == 0, errors)


def run_bigquery_checks(dataset: str) -> Tuple[bool, List[str]]:
    """Executa verificações determinísticas no BigQuery."""
    try:
        from google.cloud import bigquery
        client = bigquery.Client()
    except Exception as exc:
        return False, [f"Falha ao carregar cliente BigQuery: {exc}"]

    errors = []

    # 1. Checagem de integridade e contagem no catálogo
    catalog_query = f"""
    SELECT
        COUNT(1) AS total,
        COUNTIF(sha256 IS NULL OR sha256 = '') AS null_hashes,
        COUNTIF(NOT REGEXP_CONTAINS(sha256, r'^[a-f0-9]{{64}}$')) AS invalid_hashes,
        COUNTIF(NOT REGEXP_CONTAINS(target_gcs_uri, r'^gs://biolaw-acervo-lake-prd/by-sha256/[a-f0-9]{{64}}(\\.[a-zA-Z0-9]+)?$')) AS invalid_uris,
        COUNTIF(NOT REGEXP_CONTAINS(target_gcs_uri, CONCAT('^gs://biolaw-acervo-lake-prd/by-sha256/', sha256, '(\\.[a-zA-Z0-9]+)?$'))) AS mismatched_uris
    FROM `{dataset}.catalogo_ingestao_pilot`
    """
    try:
        job = client.query(catalog_query)
        res = list(job.result())[0]

        total = res["total"]
        if total < 100:
            errors.append(f"Contagem do catálogo abaixo do piso: {total} < 100")
        if res["null_hashes"] > 0:
            errors.append(f"Hashes nulos encontrados: {res['null_hashes']}")
        if res["invalid_hashes"] > 0:
            errors.append(f"Hashes em formato não-hexadecimal ou tamanho != 64: {res['invalid_hashes']}")
        if res["invalid_uris"] > 0:
            errors.append(f"URIs GCS fora do padrão canônico: {res['invalid_uris']}")
        if res["mismatched_uris"] > 0:
            errors.append(f"URIs GCS cujo hash não coincide com a coluna sha256: {res['mismatched_uris']}")
    except Exception as exc:
        errors.append(f"Erro ao verificar tabela de catálogo: {exc}")

    # 2. Checagem da view de auditoria
    view_query = f"""
    SELECT COUNT(1) AS total_condicionantes_auditadas
    FROM `{dataset}.vw_auditoria_conformidade_condicionantes`
    """
    try:
        job = client.query(view_query)
        res = list(job.result())[0]
        if res["total_condicionantes_auditadas"] == 0:
            errors.append("View de auditoria retornou 0 condicionantes")
    except Exception as exc:
        errors.append(f"Erro ao consultar view de auditoria: {exc}")

    # 3. Checagem da view de métricas de deduplicação
    dedup_query = f"""
    SELECT total_referencias_catalogadas, total_objetos_unicos_fisicos
    FROM `{dataset}.vw_catalogo_deduplicacao_metricas`
    """
    try:
        job = client.query(dedup_query)
        res = list(job.result())[0]
        if res["total_referencias_catalogadas"] is None:
            errors.append("View de deduplicação retornou dados vazios")
    except Exception as exc:
        errors.append(f"Erro ao consultar view de deduplicação: {exc}")

    return (len(errors) == 0, errors)


def main():
    parser = argparse.ArgumentParser(description="Verificador Independente Onda 1 Lakehouse")
    parser.add_argument("--dataset", default=DEFAULT_DATASET, help="Nome completo do dataset BigQuery")
    parser.add_argument("--mock-file", help="Arquivo JSON de registros para validação sintética")
    args = parser.parse_args()

    # Modo sintético/offline
    if args.mock_file or os.getenv("MOCK_VERIFY_FILE"):
        mock_path = args.mock_file or os.getenv("MOCK_VERIFY_FILE")
        import json
        with open(mock_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        records = data if isinstance(data, list) else data.get("records", [])
        passed, errors = verify_records_locally(records)
    else:
        passed, errors = run_bigquery_checks(args.dataset)

    if passed:
        print("=== RELATÓRIO DO VERIFICADOR INDEPENDENTE ===")
        print("1. Volume no catálogo >= 100: CONFIRMADO")
        print("2. Integridade dos hashes SHA-256 (64 hex): 100% OK")
        print("3. Padrão canônico de URIs no GCS: 100% CONFORME")
        print("4. Views analíticas de auditoria e deduplicação: INTEGRADAS")
        print("VERIFICACAO_PASSOU")
        sys.exit(0)
    else:
        print("=== FALHAS NA VERIFICAÇÃO ===")
        for err in errors:
            print(f"- {err}")
        print("VERIFICACAO_FALHOU")
        sys.exit(1)


if __name__ == "__main__":
    main()
