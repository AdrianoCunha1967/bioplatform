"""Discriminate test deletion from a still-green total count."""
import json
import tempfile
import unittest
from pathlib import Path

from scripts.ci_cohort import read_cohort, require_cohort


class CohortTests(unittest.TestCase):
    def test_missing_test_replaced_at_same_count_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Reviewed tests missing"):
            require_cohort(["module.Test.a", "new.Test.c"],
                           ["module.Test.a", "module.Test.b"])

    def test_missing_entire_module_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "module2.Test.b"):
            require_cohort(["module1.Test.a"],
                           ["module1.Test.a", "module2.Test.b"])

    def test_additional_tests_are_allowed(self):
        self.assertEqual(require_cohort(["old.Test.a", "new.Test.b"],
                                        ["old.Test.a"]), 2)

    def test_duplicate_discovery_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Duplicate discovered"):
            require_cohort(["module.Test.a", "module.Test.a"], ["module.Test.a"])

    def test_duplicate_expected_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "nonempty and unique"):
            require_cohort(["module.Test.a"], ["module.Test.a", "module.Test.a"])

    def test_empty_expected_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "nonempty and unique"):
            require_cohort(["module.Test.a"], [])

    def manifest(self, value):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name, "cohort.json")
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def test_manifest_roundtrip(self):
        path = self.manifest({"schema": "bioplatform.offline-cohort.v1",
                              "test_ids": ["module.Test.a"]})
        self.assertEqual(read_cohort(path), ["module.Test.a"])

    def test_invalid_manifest_ids_are_rejected(self):
        for ids in ([], [" "], [1], ["module.Test.a", "module.Test.a"], "not-a-list"):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                read_cohort(self.manifest({"schema": "bioplatform.offline-cohort.v1",
                                          "test_ids": ids}))

    def test_wrong_manifest_schema_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Invalid test cohort manifest"):
            read_cohort(self.manifest({"schema": "wrong", "test_ids": ["a"]}))
