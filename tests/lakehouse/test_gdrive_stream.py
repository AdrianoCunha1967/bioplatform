"""
test_gdrive_stream.py
=====================
Testes unitários para a ingestão via streaming da API Google Drive v3
sem gravação de arquivos no disco da VPS (Zero Disk Footprint).
"""

import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from pipelines.lakehouse.ingestor_acervo_lakehouse import (
    LakehouseIngestor,
    compute_sha256_from_stream,
    load_golden_set_config,
    scan_gdrive_collection,
)


class GDriveStreamIngestionTests(unittest.TestCase):
    def setUp(self):
        self.repo_root = Path(__file__).resolve().parent.parent.parent
        self.inv_path = (
            self.repo_root / "deploy" / "inventory" / "golden-sets-confirmed-20261106.json"
        )

    def test_compute_sha256_from_stream(self):
        sample_bytes = b"Streaming Lakehouse Content from Google Drive" * 500
        stream = io.BytesIO(sample_bytes)

        expected_hash = hashlib.sha256(sample_bytes).hexdigest()
        expected_size = len(sample_bytes)

        calc_hash, calc_size = compute_sha256_from_stream(stream)
        self.assertEqual(calc_hash, expected_hash)
        self.assertEqual(calc_size, expected_size)
        self.assertEqual(stream.tell(), 0, "O ponteiro do stream deve ser reposicionado no início")

    def test_load_golden_set_config_resolution(self):
        # GS-01
        cfg1 = load_golden_set_config(self.inv_path, "GS-01")
        self.assertEqual(cfg1["codigo_empreendimento"], "EOL-RS-002")
        self.assertTrue(cfg1["gdrive_folder_id"])
        self.assertEqual(cfg1["source_tag"], "gdrive_GS-01_GranSul_Statkraft")

        # GS-02
        cfg2 = load_golden_set_config(self.inv_path, "GS-02")
        self.assertEqual(cfg2["codigo_empreendimento"], "EOL-RS-003")

        # GS-03
        cfg3 = load_golden_set_config(self.inv_path, "GS-03")
        self.assertEqual(cfg3["codigo_empreendimento"], "PCH-RS-001")

        # Canonical root
        cfg_canon = load_golden_set_config(self.inv_path, "canonical")
        self.assertEqual(cfg_canon["name"], "Acervo_Golden_Sets_Canonico")
        self.assertEqual(cfg_canon["gdrive_folder_id"], "11JPJYLcwp8ZD90WZskg0QjaWHR1rBEAy")

        # Inexistente deve lançar KeyError
        with self.assertRaises(KeyError):
            load_golden_set_config(self.inv_path, "GS-NONEXISTENT")

    def test_scan_gdrive_collection_filtering_and_shortcuts(self):
        mock_drive_service = MagicMock()
        mock_files_resource = MagicMock()
        mock_drive_service.files.return_value = mock_files_resource

        # Simulação de resposta da API do Google Drive
        # Item 1: Arquivo PDF válido
        # Item 2: Arquivo temporário (~$temp.docx) -> deve ser ignorado
        # Item 3: Arquivo oculto (.config.json) -> deve ser ignorado
        # Item 4: Atalho para pasta subdiretório
        # Item 5: Arquivo nativo Google Docs -> deve ser ignorado
        page1_response = {
            "files": [
                {
                    "id": "file_pdf_1",
                    "name": "relatorio_ambiental.pdf",
                    "mimeType": "application/pdf",
                    "size": "1048576",
                },
                {
                    "id": "temp_file_2",
                    "name": "~$temp.docx",
                    "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    "size": "500",
                },
                {
                    "id": "hidden_file_3",
                    "name": ".env",
                    "mimeType": "text/plain",
                    "size": "100",
                },
                {
                    "id": "shortcut_4",
                    "name": "Subpasta_Atalho",
                    "mimeType": "application/vnd.google-apps.shortcut",
                    "shortcutDetails": {
                        "targetId": "target_folder_sub",
                        "targetMimeType": "application/vnd.google-apps.folder",
                    },
                },
                {
                    "id": "gdoc_5",
                    "name": "Documento_Nativo",
                    "mimeType": "application/vnd.google-apps.document",
                },
            ],
            "nextPageToken": None,
        }

        # Resposta da subpasta (recursiva)
        page_subfolder_response = {
            "files": [
                {
                    "id": "file_sub_1",
                    "name": "mapa_estudo.dwg",
                    "mimeType": "image/vnd.dwg",
                    "size": "2048576",
                }
            ],
            "nextPageToken": None,
        }

        def mock_list_side_effect(**kwargs):
            q = kwargs.get("q", "")
            mock_req = MagicMock()
            if "target_folder_sub" in q:
                mock_req.execute.return_value = page_subfolder_response
            else:
                mock_req.execute.return_value = page1_response
            return mock_req

        mock_files_resource.list.side_effect = mock_list_side_effect

        items = list(
            scan_gdrive_collection(
                drive_service=mock_drive_service,
                folder_id="root_folder_test",
                recursive=True,
            )
        )

        names = [item["file_name"] for item in items]
        self.assertIn("relatorio_ambiental.pdf", names)
        self.assertIn("mapa_estudo.dwg", names)
        self.assertNotIn("~$temp.docx", names)
        self.assertNotIn(".env", names)
        self.assertNotIn("Documento_Nativo", names)
        self.assertEqual(len(items), 2)

        # Valida caminho relativo da subpasta
        sub_item = next(i for i in items if i["file_name"] == "mapa_estudo.dwg")
        self.assertEqual(sub_item["relative_path"], "Subpasta_Atalho/mapa_estudo.dwg")

    def test_gdrive_streaming_ingestion_and_deduplication_in_memory(self):
        payload_1 = b"Conteudo unico do arquivo 1 da FEPAM"
        payload_2 = b"Conteudo exatamente identico duplicado"

        mock_storage = MagicMock()
        mock_bucket = MagicMock()
        mock_blob = MagicMock()
        mock_storage.bucket.return_value = mock_bucket
        mock_bucket.blob.return_value = mock_blob

        mock_bq = MagicMock()
        mock_bq.insert_rows_json.return_value = []  # Sucesso sem erros

        ingestor = LakehouseIngestor(
            bucket_name="biolaw-acervo-lake-prd",
            dataset_name="biolaw-automation-prd.biolaw_lakehouse",
            dry_run=False,
            storage_client=mock_storage,
            bq_client=mock_bq,
        )

        # Ingestão 1
        r1 = ingestor.ingest_file(
            file_info={
                "drive_file_id": "drv_001",
                "file_name": "licenca_previa.pdf",
                "relative_path": "LP/licenca_previa.pdf",
                "extension": ".pdf",
                "mime_type": "application/pdf",
                "stream_data": payload_1,
            },
            source_tag="gdrive_test",
            empreendimento="EOL-RS-002",
            condicionante="COND-ESP-01",
        )

        self.assertEqual(r1["upload_status"], "UPLOADED")
        self.assertFalse(r1["is_deduplicated"])
        self.assertEqual(r1["bq_status"], "BQ_INSERT_OK")
        mock_blob.upload_from_file.assert_called_once()

        # Ingestão 2: Arquivo com payload diferente
        mock_blob.reset_mock()
        r2 = ingestor.ingest_file(
            file_info={
                "drive_file_id": "drv_002",
                "file_name": "relatorio_fauna.pdf",
                "relative_path": "Fauna/relatorio_fauna.pdf",
                "extension": ".pdf",
                "mime_type": "application/pdf",
                "stream_data": payload_2,
            },
            source_tag="gdrive_test",
            empreendimento="EOL-RS-002",
            condicionante="COND-ESP-02",
        )
        self.assertEqual(r2["upload_status"], "UPLOADED")
        self.assertFalse(r2["is_deduplicated"])
        mock_blob.upload_from_file.assert_called_once()

        # Ingestão 3: Duplicata lógica do payload 2 (mesmo conteúdo, outro arquivo/condicionante)
        mock_blob.reset_mock()
        r3 = ingestor.ingest_file(
            file_info={
                "drive_file_id": "drv_003",
                "file_name": "copia_relatorio_fauna.pdf",
                "relative_path": "Auditoria/copia_relatorio_fauna.pdf",
                "extension": ".pdf",
                "mime_type": "application/pdf",
                "stream_data": payload_2,
            },
            source_tag="gdrive_test",
            empreendimento="EOL-RS-002",
            condicionante="COND-ESP-03",
        )
        self.assertEqual(r3["upload_status"], "SKIPPED_DEDUPLICATED")
        self.assertTrue(r3["is_deduplicated"])
        # NENHUM upload deve ser acionado para a duplicata
        mock_blob.upload_from_file.assert_not_called()
        # Mas DEVE registrar no BigQuery para conformidade da condicionante
        self.assertEqual(r3["bq_status"], "BQ_INSERT_OK")
        # URI deve reutilizar o objeto canônico já existente
        self.assertEqual(r3["target_gcs_uri"], r2["target_gcs_uri"])


if __name__ == "__main__":
    unittest.main()
