#!/usr/bin/env python3
"""
check_catalogo_count.py
=======================
Verificador determinístico da contagem de registros no catálogo do BigQuery.
Critério Onda 1: Retornar CATALOGO_INCREMENTADO_OK se total >= 100.
"""

import argparse
import os
import sys

DEFAULT_DATASET = "biolaw-automation-prd.biolaw_lakehouse"
DEFAULT_TABLE = "catalogo_ingestao_pilot"
TARGET_MIN_COUNT = 100


def get_catalogo_count(dataset: str, table: str, mock_count: int = None) -> int:
    if mock_count is not None:
        return mock_count

    # Checa variável de ambiente para testes offline/sandbox
    env_mock = os.getenv("MOCK_CATALOGO_COUNT")
    if env_mock is not None:
        return int(env_mock)

    try:
        from google.cloud import bigquery

        client = bigquery.Client()
        query = f"SELECT COUNT(1) AS total FROM `{dataset}.{table}`"
        query_job = client.query(query)
        results = list(query_job.result())
        if not results:
            return 0
        return int(results[0]["total"])
    except Exception as exc:
        sys.stderr.write(f"Erro ao consultar contagem no BigQuery: {exc}\n")
        return -1


def main():
    parser = argparse.ArgumentParser(description="Verificador de Contagem do Catálogo BigQuery")
    parser.add_argument("--dataset", default=DEFAULT_DATASET, help="Nome completo do dataset")
    parser.add_argument("--table", default=DEFAULT_TABLE, help="Nome da tabela de catálogo")
    parser.add_argument("--min-count", type=int, default=TARGET_MIN_COUNT, help="Piso mínimo esperado")
    parser.add_argument("--mock-count", type=int, default=None, help="Mock para testes locais")
    args = parser.parse_args()

    count = get_catalogo_count(args.dataset, args.table, mock_count=args.mock_count)

    if count < 0:
        print("FALHA_CONEXAO_BIGQUERY")
        sys.exit(2)

    print(f"Total de registros no catálogo: {count} (Piso exigido: {args.min_count})")

    if count >= args.min_count:
        print("CATALOGO_INCREMENTADO_OK")
        sys.exit(0)
    else:
        print(f"CONTAGEM_INSUFICIENTE: {count} < {args.min_count}")
        sys.exit(1)


if __name__ == "__main__":
    main()
