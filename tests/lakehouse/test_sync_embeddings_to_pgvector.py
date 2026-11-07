"""
test_sync_embeddings_to_pgvector.py
===================================
Testes unitários do pipeline de sincronização vetorial e índice HNSW no pgvector.
"""

import unittest
from unittest.mock import MagicMock

from pipelines.lakehouse.sync_embeddings_to_pgvector import (
    DDL_PGVECTOR,
    generate_synthetic_embedding_records,
    init_pgvector_schema,
    search_semantic_chunks,
    upsert_embeddings_batch,
)


class SyncEmbeddingsToPgvectorTests(unittest.TestCase):

    def test_generate_synthetic_embedding_records(self):
        records = generate_synthetic_embedding_records(limit=5, empreendimento="EOL-RS-002")
        self.assertEqual(len(records), 5)
        for r in records:
            self.assertEqual(len(r["sha256"]), 64)
            self.assertEqual(len(r["embedding"]), 1024)
            self.assertEqual(r["empreendimento"], "EOL-RS-002")
            self.assertIn("Condicionante Ambiental", r["conteudo_texto"])

    def test_init_pgvector_schema_executes_ddl(self):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        success = init_pgvector_schema(mock_conn)
        self.assertTrue(success)
        mock_cur.execute.assert_called_once_with(DDL_PGVECTOR)
        mock_conn.commit.assert_called_once()

        # Verifica componentes do DDL
        self.assertIn("vector(1024)", DDL_PGVECTOR)
        self.assertIn("hnsw (embedding vector_cosine_ops)", DDL_PGVECTOR)
        self.assertIn("m = 16, ef_construction = 64", DDL_PGVECTOR)

    def test_upsert_embeddings_batch(self):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        records = [
            {
                "sha256": "a" * 64,
                "chunk_index": 0,
                "empreendimento": "EOL-RS-002",
                "file_name": "licenca.pdf",
                "conteudo_texto": "Trecho 1",
                "embedding": [0.1] * 1024,
            }
        ]

        count = upsert_embeddings_batch(mock_conn, records)
        self.assertEqual(count, 1)
        mock_cur.execute.assert_called_once()
        mock_conn.commit.assert_called_once()

    def test_search_semantic_chunks(self):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        mock_cur.fetchall.return_value = [
            (1, "b" * 64, 0, "EOL-RS-002", "doc.pdf", "Texto de conformidade", 0.985)
        ]

        results = search_semantic_chunks(mock_conn, [0.1] * 1024, limit=1)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["id"], 1)
        self.assertEqual(results[0]["score_similaridade"], 0.985)
        self.assertEqual(results[0]["file_name"], "doc.pdf")


if __name__ == "__main__":
    unittest.main()
