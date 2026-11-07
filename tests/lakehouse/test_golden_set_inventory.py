"""Testes para o inventário dos Golden Sets da BioPlatform."""

import json
import unittest
from pathlib import Path


class GoldenSetInventoryTests(unittest.TestCase):
    def setUp(self):
        self.repo_root = Path(__file__).resolve().parent.parent.parent

    def test_golden_sets_inventory_structure(self):
        inv_path = self.repo_root / "deploy" / "inventory" / "golden-sets-confirmed-20261106.json"
        self.assertTrue(inv_path.exists(), "O arquivo golden-sets-confirmed-20261106.json deve existir")

        with open(inv_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        self.assertEqual(data.get("schema"), "bioplatform.golden-sets-inventory.v1")
        self.assertTrue(data.get("read_only_policy_enforced"))
        self.assertEqual(data.get("canonical_bucket"), "gs://biolaw-acervo-lake-prd")

        projects = data.get("projects", {})
        self.assertIn("GS-01_GranSul_Statkraft", projects)
        self.assertIn("GS-02_Pampeiro", projects)
        self.assertIn("GS-03_PCH_Rincao", projects)

        # Gran Sul deve ter EOL-RS-002
        gransul = projects["GS-01_GranSul_Statkraft"]
        self.assertEqual(gransul.get("codigo_empreendimento"), "EOL-RS-002")
        self.assertEqual(gransul.get("sector"), "eolico")
        self.assertEqual(gransul.get("agency"), "FEPAM")
        self.assertEqual(gransul.get("state"), "RS")
        self.assertEqual(gransul.get("total_files"), 1343)
        self.assertTrue(gransul.get("drive_shortcut_id"))

        # Valida pasta raiz canônica no Google Drive
        drive_root = data.get("canonical_drive_root", {})
        self.assertEqual(drive_root.get("name"), "Acervo_Golden_Sets_Canonico")
        self.assertEqual(drive_root.get("folder_id"), "11JPJYLcwp8ZD90WZskg0QjaWHR1rBEAy")


if __name__ == "__main__":
    unittest.main()
