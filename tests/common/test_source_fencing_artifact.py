"""Integrity checks only; PostgreSQL fixture execution is deliberately separate."""
import hashlib
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / 'tests' / 'fixtures' / 'source_fencing'
MANIFEST_DIGEST = 'ae9f875440492eedbfc0fb0163463eab6230b732b677dbe201e14ca8342fc845'


class SourceFencingArtifactTests(unittest.TestCase):
    def test_reviewed_snapshot_matches_manifest_and_migration(self):
        raw = (FIXTURE / 'manifest.json').read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), MANIFEST_DIGEST)
        manifest = json.loads(raw)
        self.assertEqual(manifest['schema'], 'synthetic-fencing-snapshot-v1')
        self.assertEqual(manifest['reference_run_id'], 25946)
        names = {
            'fence.sql.txt', 'fence_probe.py.txt', 'pg_probe.py.txt',
            'gate.py.txt', 'schema.sql.txt', 'definer.sql.txt',
            'effect_schema.sql.txt',
        }
        self.assertEqual(set(manifest['files']), names)
        for name in names:
            path = FIXTURE / name
            self.assertFalse(path.is_symlink())
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),
                             manifest['files'][name], name)
        migration = ROOT / 'deploy' / 'migrations' / 'integration' / '001_integration_events_effects.sql'
        self.assertEqual(hashlib.sha256(migration.read_bytes()).hexdigest(),
                         manifest['files']['effect_schema.sql.txt'])


if __name__ == '__main__':
    unittest.main()
