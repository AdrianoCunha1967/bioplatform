#!/usr/bin/env python3
"""
execute_onda2_live.py
=====================
Executor da Onda 2 de ingestão dos Golden Sets da BioPlatform_:
- GS-01: Gran Sul - Statkraft (EOL-RS-002, 1.343 documentos)
- GS-02: Pampeiro (EOL-RS-003, 912 documentos)
- GS-03: PCH Rincão (PCH-RS-001, 662 documentos)

Executa streaming in-memory de chunks de 64 KB na RAM (Zero Disk Footprint na VPS),
com upload atômico para gs://biolaw-acervo-lake-prd/by-sha256/, registro no BigQuery
e emissão de eventos assinados via EventDispatcher.
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from integrations.communications.notifier import EventDispatcher, PlatformEvent
from pipelines.lakehouse.wave_orchestrator import WaveOrchestrator


def main():
    parser = argparse.ArgumentParser(description="Disparador da Onda 2 dos Golden Sets (Acervo Completo)")
    parser.add_argument("--limit-per-set", type=int, default=100, help="Limite de arquivos por Golden Set no lote (padrão: 100)")
    parser.add_argument("--dry-run", action="store_true", help="Executa em modo dry-run sem gravação no GCP")
    parser.add_argument("--output-json", type=Path, default=None, help="Caminho para exportar recibo da Onda 2")
    args = parser.parse_args()

    print("============================================================")
    print("=== DISPARANDO ONDA 2 DOS GOLDEN SETS (INGESTÃO STREAMING) ===")
    print("============================================================")
    print(f"Data/Hora UTC: {datetime.now(timezone.utc).isoformat()}")
    print(f"Modo: {'DRY-RUN (Simulação Segura)' if args.dry_run else 'PRODUÇÃO / GCP LIVE'}")
    print(f"Limite por conjunto: {args.limit_per_set} docs")
    print(f"GCS Target: gs://biolaw-acervo-lake-prd/by-sha256/ (UBLA Ativo)")
    print(f"BigQuery: biolaw_lakehouse.catalogo_ingestao_pilot")
    print("============================================================\n")

    dispatcher = EventDispatcher()
    orchestrator = WaveOrchestrator(dry_run=args.dry_run, dispatcher=dispatcher)

    golden_sets = [
        ("GS-01", "Gran Sul - Statkraft", "EOL-RS-002", args.limit_per_set),
        ("GS-02", "Pampeiro", "EOL-RS-003", args.limit_per_set),
        ("GS-03", "PCH Rincão", "PCH-RS-001", args.limit_per_set),
    ]

    results = []
    total_processed = 0
    total_unique = 0
    total_dedup = 0
    total_savings = 0
    total_errors = 0

    for code, name, emp, limit in golden_sets:
        print(f"\n>>> [ONDA 2] Processando {code} ({name} • {emp}) - Limite: {limit} arquivos...")
        try:
            summary = orchestrator.execute_golden_set(code, limit=limit)
            results.append({"golden_set": code, "empreendimento": emp, "summary": summary, "status": "SUCCESS"})
            total_processed += summary.get("batch_processed_count", 0)
            total_unique += summary.get("unique_objects_count", 0)
            total_dedup += summary.get("deduplicated_count", 0)
            total_savings += summary.get("savings_bytes", 0)
            total_errors += summary.get("errors_count", 0)
        except Exception as exc:
            print(f"⚠ Erro ao processar {code}: {exc}")
            results.append({"golden_set": code, "empreendimento": emp, "error": str(exc), "status": "FAILED"})
            total_errors += 1

    # Emitir evento final da Onda 2
    final_event = PlatformEvent.create(
        event_type="LAKEHOUSE_ONDA2_BATCH_EXECUTED",
        severity="SUCCESS" if total_errors == 0 else "WARNING",
        empreendimento="CANONICAL",
        payload={
            "total_files_processed": total_processed,
            "unique_objects_count": total_unique,
            "deduplicated_count": total_dedup,
            "savings_bytes": total_savings,
            "errors_count": total_errors,
            "dry_run": args.dry_run,
        },
    )
    receipt = dispatcher.dispatch(final_event)

    consolidated = {
        "schema": "bioplatform.lakehouse-onda2-receipt.v1",
        "executed_at_utc": datetime.now(timezone.utc).isoformat(),
        "dry_run": args.dry_run,
        "summary": {
            "total_processed": total_processed,
            "total_unique": total_unique,
            "total_dedup": total_dedup,
            "total_savings_bytes": total_savings,
            "total_errors": total_errors,
        },
        "batches": results,
        "notification_receipt": receipt,
    }

    out_json = json.dumps(consolidated, indent=2, ensure_ascii=False)
    print("\n=== RESUMO CONSOLIDADO DA EXECUÇÃO DA ONDA 2 ===")
    print(out_json)

    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        with open(args.output_json, "w", encoding="utf-8") as f:
            f.write(out_json)
        print(f"\n✔ Recibo gravado em: {args.output_json}")

    return 0 if total_errors == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
