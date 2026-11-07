"""Testes unitários para os verificadores da Onda 1 do Lakehouse."""

import tempfile
import unittest
from pathlib import Path

from pipelines.lakehouse.verifiers.check_catalogo_count import get_catalogo_count
from pipelines.lakehouse.verifiers.biolaw_lakehouse_onda1_verify import verify_records_locally


class LakehouseVerifiersTests(unittest.TestCase):
    def test_check_catalogo_count_mock(self):
        count_ok = get_catalogo_count("dataset", "table", mock_count=139)
        self.assertEqual(count_ok, 139)

        count_low = get_catalogo_count("dataset", "table", mock_count=16)
        self.assertEqual(count_low, 16)

    def test_verify_records_locally_success(self):
        # Gera 100 registros sintéticos válidos
        records = []
        for i in range(105):
            sha = f"{i:064x}"
            records.append({
                "sha256": sha,
                "target_gcs_uri": f"gs://biolaw-acervo-lake-prd/by-sha256/{sha}.pdf",
                "file_name": f"doc_{i}.pdf",
            })

        passed, errors = verify_records_locally(records)
        self.assertTrue(passed)
        self.assertEqual(len(errors), 0)

    def test_verify_records_locally_catches_invalid_hash_or_count(self):
        # Apenas 2 registros com hash inválido
        records = [
            {"sha256": "short_hash", "target_gcs_uri": "gs://biolaw-acervo-lake-prd/by-sha256/short_hash.pdf"},
            {"sha256": "1234", "target_gcs_uri": "http://invalid-uri"},
        ]
        passed, errors = verify_records_locally(records)
        self.assertFalse(passed)
        # Deve acusar volume insuficiente e hashes/URIs inválidos
        self.assertTrue(any("insuficiente" in e for e in errors))
        self.assertTrue(any("inválido" in e for e in errors))


if __name__ == "__main__":
    unittest.main()
