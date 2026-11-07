"""Testes unitários e sintéticos para o ingestor do Data Lakehouse."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from pipelines.lakehouse.ingestor_acervo_lakehouse import (
    LakehouseIngestor,
    compute_sha256_streaming,
    scan_local_collection,
)


class LakehouseIngestorTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.base_path = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_compute_sha256_streaming_matches_hashlib(self):
        test_file = self.base_path / "sample.txt"
        content = b"Conteudo de teste para validacao de streaming SHA-256." * 1000
        test_file.write_bytes(content)

        expected_hash = hashlib.sha256(content).hexdigest()
        expected_size = len(content)

        calc_hash, calc_size = compute_sha256_streaming(test_file)
        self.assertEqual(calc_hash, expected_hash)
        self.assertEqual(calc_size, expected_size)

    def test_scan_local_collection_ignores_hidden_and_temp(self):
        (self.base_path / "valid1.pdf").write_bytes(b"%PDF-1.4...")
        (self.base_path / ".hidden.pdf").write_bytes(b"%PDF-1.4...")
        (self.base_path / "~$temp.docx").write_bytes(b"temp")
        (self.base_path / "subfolder").mkdir()
        (self.base_path / "subfolder" / "valid2.xlsx").write_bytes(b"sheet data")

        scanned = list(scan_local_collection(self.base_path))
        scanned_names = {item["file_name"] for item in scanned}

        self.assertIn("valid1.pdf", scanned_names)
        self.assertIn("valid2.xlsx", scanned_names)
        self.assertNotIn(".hidden.pdf", scanned_names)
        self.assertNotIn("~$temp.docx", scanned_names)
        self.assertEqual(len(scanned), 2)

    def test_scan_local_collection_respects_max_file_size(self):
        small = self.base_path / "small.txt"
        large = self.base_path / "large.bin"
        small.write_bytes(b"abc")
        large.write_bytes(b"x" * 2000)

        scanned = list(scan_local_collection(self.base_path, max_file_size=1000))
        self.assertEqual(len(scanned), 1)
        self.assertEqual(scanned[0]["file_name"], "small.txt")

    def test_dry_run_ingestion_and_deduplication(self):
        f1 = self.base_path / "doc1.pdf"
        f2 = self.base_path / "doc2.pdf"  # Arquivo duplicado com mesmo conteudo
        f3 = self.base_path / "doc3.pdf"  # Arquivo distinto

        same_content = b"Documento identico para testar deduplicacao."
        f1.write_bytes(same_content)
        f2.write_bytes(same_content)
        f3.write_bytes(b"Outro documento completamente diferente.")

        ingestor = LakehouseIngestor(dry_run=True)
        res = ingestor.run_batch(
            base_path=self.base_path,
            source_tag="test_suite",
            empreendimento="EOL-RS-002",
            condicionante="COND-ESP-01",
        )

        summary = res["summary"]
        self.assertEqual(summary["batch_processed_count"], 3)
        self.assertEqual(summary["unique_objects_count"], 2)
        self.assertEqual(summary["deduplicated_count"], 1)
        self.assertTrue(summary["savings_bytes"] > 0)
        self.assertTrue(summary["dry_run"])

        records = res["records"]
        # Um dos dois mesmos conteúdos deve ser marcado como duplicado
        dedup_records = [r for r in records if r["is_deduplicated"]]
        self.assertEqual(len(dedup_records), 1)
        self.assertEqual(dedup_records[0]["upload_status"], "SKIPPED_DEDUPLICATED")

    def test_scan_local_collection_prunes_nested_hidden_directories(self):
        hidden_dir = self.base_path / ".secrets"
        hidden_dir.mkdir()
        (hidden_dir / "credentials.json").write_bytes(b'{"key": "secret"}')
        (self.base_path / "public.pdf").write_bytes(b"%PDF...")

        scanned = list(scan_local_collection(self.base_path))
        scanned_names = {item["file_name"] for item in scanned}

        self.assertIn("public.pdf", scanned_names)
        self.assertNotIn("credentials.json", scanned_names)
        self.assertEqual(len(scanned), 1)

    def test_duplicate_file_reuses_original_uploaded_uri(self):
        f1 = self.base_path / "original.pdf"
        f2 = self.base_path / "copy.dat"  # Mesma carga binária, extensão diferente
        content = b"Conteudo exatamente identico para teste de URI."
        f1.write_bytes(content)
        f2.write_bytes(content)

        ingestor = LakehouseIngestor(dry_run=True)
        r1 = ingestor.ingest_file(
            {"local_path": f1, "file_name": "original.pdf", "relative_path": "original.pdf", "extension": ".pdf", "mime_type": "application/pdf"},
            source_tag="test",
        )
        r2 = ingestor.ingest_file(
            {"local_path": f2, "file_name": "copy.dat", "relative_path": "copy.dat", "extension": ".dat", "mime_type": "application/octet-stream"},
            source_tag="test",
        )

        self.assertEqual(r1["sha256"], r2["sha256"])
        self.assertTrue(r2["is_deduplicated"])
        # A URI da duplicata DEVE coincidir exatamente com a URI do objeto original carregado (.pdf)
        self.assertEqual(r1["target_gcs_uri"], r2["target_gcs_uri"])
        self.assertTrue(r2["target_gcs_uri"].endswith(".pdf"))


if __name__ == "__main__":
    unittest.main()
