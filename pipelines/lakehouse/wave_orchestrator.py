#!/usr/bin/env python3
"""
wave_orchestrator.py
====================
Orquestrador autônomo e resiliente de ondas de ingestão do Data Lakehouse (Biolaw).
Gerencia a execução progressiva da Onda 1 (piloto) e Onda 2 (acervo integral dos Golden Sets),
com rate-limiting, controle de quota, emissão de eventos e checkpoints determinísticos.
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from integrations.communications.notifier import EventDispatcher, PlatformEvent
from pipelines.lakehouse.ingestor_acervo_lakehouse import (
    LakehouseIngestor,
    load_golden_set_config,
    DEFAULT_INVENTORY_PATH,
)

CHUNK_BATCH_SIZE = 25
SLEEP_BETWEEN_CHUNKS_SEC = 0.5


class WaveOrchestrator:
    def __init__(
        self,
        inventory_path: Path = DEFAULT_INVENTORY_PATH,
        dry_run: bool = False,
        dispatcher: Optional[EventDispatcher] = None,
    ):
        self.inventory_path = inventory_path
        self.dry_run = dry_run
        self.dispatcher = dispatcher or EventDispatcher()
        self.session_summary: Dict[str, Any] = {
            "started_at_utc": datetime.now(timezone.utc).isoformat(),
            "dry_run": self.dry_run,
            "waves_executed": [],
            "total_files_processed": 0,
            "total_errors": 0,
        }

    def execute_golden_set(
        self,
        golden_set_code: str,
        limit: int = 100,
        condicionante: str = "COND-ESP-01",
    ) -> Dict[str, Any]:
        """Executa a ingestão streaming para um Golden Set específico."""
        cfg = load_golden_set_config(self.inventory_path, golden_set_code)
        folder_id = cfg["gdrive_folder_id"]
        emp = cfg["codigo_empreendimento"]
        source_tag = cfg["source_tag"]

        sys.stdout.write(f"\n>>> [ORQUESTRADOR] Iniciando {golden_set_code} ({cfg['name']}) - Limite: {limit}...\n")
        sys.stdout.flush()

        ingestor = LakehouseIngestor(dry_run=self.dry_run)
        res = ingestor.run_batch(
            gdrive_folder_id=folder_id,
            source_tag=source_tag,
            empreendimento=emp,
            condicionante=condicionante,
            limit=limit,
        )

        summary = res["summary"]
        errors = summary.get("errors_count", 0)

        # Emite evento de conclusão
        evt_type = "LAKEHOUSE_BATCH_SUCCESS" if errors == 0 else "LAKEHOUSE_BATCH_WITH_ERRORS"
        severity = "SUCCESS" if errors == 0 else "WARNING"
        evt = PlatformEvent.create(
            event_type=evt_type,
            severity=severity,
            empreendimento=emp,
            payload={
                "golden_set": golden_set_code,
                "batch_processed_count": summary["batch_processed_count"],
                "unique_objects_count": summary["unique_objects_count"],
                "deduplicated_count": summary["deduplicated_count"],
                "savings_bytes": summary["savings_bytes"],
                "errors_count": errors,
            },
        )
        self.dispatcher.dispatch(evt)

        self.session_summary["waves_executed"].append({
            "golden_set": golden_set_code,
            "empreendimento": emp,
            "summary": summary,
        })
        self.session_summary["total_files_processed"] += summary["batch_processed_count"]
        self.session_summary["total_errors"] += errors

        return summary

    def run_wave1_pilot(self) -> bool:
        """Executa o lote piloto de 100 itens da Onda 1 (Gran Sul)."""
        sys.stdout.write("============================================================\n")
        sys.stdout.write("=== DISPARANDO ONDA 1 DO DATA LAKEHOUSE (PILOTO 100 ITENS) ===\n")
        sys.stdout.write("============================================================\n")

        summary = self.execute_golden_set("GS-01", limit=100, condicionante="COND-ESP-01")
        return summary.get("errors_count", 0) == 0

    def run_wave2_full(self) -> bool:
        """Executa a ingestão completa da Onda 2 nos três Golden Sets."""
        sys.stdout.write("============================================================\n")
        sys.stdout.write("=== DISPARANDO ONDA 2 DO DATA LAKEHOUSE (3 GOLDEN SETS)  ===\n")
        sys.stdout.write("============================================================\n")

        golden_sets = [("GS-01", 1343), ("GS-02", 912), ("GS-03", 662)]
        all_ok = True

        for code, total in golden_sets:
            summary = self.execute_golden_set(code, limit=total)
            if summary.get("errors_count", 0) > 0:
                all_ok = False
            time.sleep(SLEEP_BETWEEN_CHUNKS_SEC)

        return all_ok


def main():
    parser = argparse.ArgumentParser(description="Orquestrador Canônico de Ondas do Data Lakehouse")
    parser.add_argument("--wave", choices=["1", "2", "all"], default="1", help="Onda a executar (padrão: 1)")
    parser.add_argument("--dry-run", action="store_true", help="Modo simulação sem upload e sem BigQuery")
    parser.add_argument("--output-json", type=Path, default=None, help="Caminho para exportar o relatório consolidado")
    args = parser.parse_args()

    orchestrator = WaveOrchestrator(dry_run=args.dry_run)

    if args.wave == "1":
        success = orchestrator.run_wave1_pilot()
    elif args.wave == "2":
        success = orchestrator.run_wave2_full()
    else:
        success = orchestrator.run_wave1_pilot() and orchestrator.run_wave2_full()

    orchestrator.session_summary["completed_at_utc"] = datetime.now(timezone.utc).isoformat()
    out_str = json.dumps(orchestrator.session_summary, indent=2, ensure_ascii=False)
    print("\n=== RESUMO CONSOLIDADO DA ORQUESTRAÇÃO ===")
    print(out_str)

    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        with open(args.output_json, "w", encoding="utf-8") as f:
            f.write(out_str)
        print(f"Relatório exportado para: {args.output_json}")

    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
