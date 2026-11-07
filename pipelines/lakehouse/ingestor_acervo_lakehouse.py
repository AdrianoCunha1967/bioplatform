#!/usr/bin/env python3
"""
ingestor_acervo_lakehouse.py
============================
Ingestor canônico, streaming, determinístico e idempotente do Data Lakehouse
da BioPlatform_ (Biolaw).

Diretrizes e Guard-rails V2:
- Custo incremental zero: não realiza varreduras integrais desnecessárias.
- Pegada de disco zero na VPS: streaming em memória via buffer fixo de 64 KB,
  sem persistir arquivos brutos no sistema de arquivos local.
- Chave canônica universal: SHA-256 de cada objeto.
- Storage Canônico: gs://biolaw-acervo-lake-prd/by-sha256/{sha256}{ext}
- Imutabilidade: if_generation_match=0 em todo upload.
- Catálogo BigQuery: biolaw-automation-prd.biolaw_lakehouse.catalogo_ingestao_pilot
- Limite de segurança: teto padrão de 64 MiB por arquivo e lote configurável.
"""

import argparse
import hashlib
import io
import json
import mimetypes
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional, Set, Tuple

CHUNK_SIZE = 64 * 1024  # 64 KB streaming buffer
DEFAULT_MAX_FILE_SIZE_BYTES = 64 * 1024 * 1024  # 64 MiB
DEFAULT_BATCH_LIMIT = 50
CANONICAL_BUCKET = "biolaw-acervo-lake-prd"
CANONICAL_PREFIX = "by-sha256"
CANONICAL_DATASET = "biolaw-automation-prd.biolaw_lakehouse"
CATALOG_TABLE = "catalogo_ingestao_pilot"

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_INVENTORY_PATH = (
    REPO_ROOT / "deploy" / "inventory" / "golden-sets-confirmed-20261106.json"
)


def compute_sha256_streaming(file_path: Path) -> Tuple[str, int]:
    """
    Calcula o hash SHA-256 e tamanho de um arquivo local via streaming com buffer fixo.
    Garante consumo mínimo e previsível de memória.
    """
    hasher = hashlib.sha256()
    total_bytes = 0
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(CHUNK_SIZE)
            if not chunk:
                break
            hasher.update(chunk)
            total_bytes += len(chunk)
    return hasher.hexdigest(), total_bytes


def compute_sha256_from_stream(stream: io.BytesIO) -> Tuple[str, int]:
    """
    Calcula o hash SHA-256 e tamanho a partir de um buffer em memória.
    Reposiciona o ponteiro no início ao concluir.
    """
    hasher = hashlib.sha256()
    stream.seek(0)
    total_bytes = 0
    while True:
        chunk = stream.read(CHUNK_SIZE)
        if not chunk:
            break
        hasher.update(chunk)
        total_bytes += len(chunk)
    stream.seek(0)
    return hasher.hexdigest(), total_bytes


def scan_local_collection(
    base_path: Path, max_file_size: int = DEFAULT_MAX_FILE_SIZE_BYTES
) -> Generator[Dict[str, Any], None, None]:
    """
    Varre recursivamente o diretório do acervo local, gerando metadados de cada arquivo.
    Ignora arquivos temporários, ocultos ou que excedam o teto de tamanho.
    """
    if not base_path.exists() or not base_path.is_dir():
        raise FileNotFoundError(f"Diretório de acervo não encontrado: {base_path}")

    for root, dirs, files in os.walk(base_path):
        # Poda diretórios ocultos (ex: .git, .secrets) in-place para evitar varredura interna
        dirs[:] = [d for d in dirs if not d.startswith(".")]

        for fname in sorted(files):
            if fname.startswith(".") or fname.startswith("~$") or fname.endswith(".tmp"):
                continue

            full_path = Path(root) / fname
            try:
                st = full_path.stat()
                file_size = st.st_size
            except OSError as err:
                sys.stderr.write(f"Aviso: Erro ao ler atributos de {full_path}: {err}\n")
                continue

            if file_size > max_file_size:
                sys.stderr.write(
                    f"Aviso: Arquivo excede o teto ({file_size} > {max_file_size} bytes): {full_path}\n"
                )
                continue

            rel_path = full_path.relative_to(base_path).as_posix()
            ext = full_path.suffix.lower()
            mime, _ = mimetypes.guess_type(str(full_path))

            yield {
                "local_path": full_path,
                "relative_path": rel_path,
                "file_name": fname,
                "extension": ext,
                "mime_type": mime or "application/octet-stream",
                "size_bytes": file_size,
            }


def scan_gdrive_collection(
    drive_service: Any,
    folder_id: str,
    base_rel_path: str = "",
    max_file_size: int = DEFAULT_MAX_FILE_SIZE_BYTES,
    recursive: bool = True,
    visited_folder_ids: Optional[Set[str]] = None,
) -> Generator[Dict[str, Any], None, None]:
    """
    Varre recursivamente uma pasta no Google Drive via API v3.
    Resolve atalhos (shortcuts) transparentemente e ignora pastas/arquivos ocultos ou temporários.
    Gera metadados sem gravar nenhum byte no disco da VPS.
    """
    if drive_service is None:
        return

    if visited_folder_ids is None:
        visited_folder_ids = set()

    # Se folder_id for um atalho de pasta, resolve transparentemente para o targetId
    try:
        root_meta = (
            drive_service.files()
            .get(
                fileId=folder_id,
                fields="id, name, mimeType, shortcutDetails",
                supportsAllDrives=True,
            )
            .execute()
        )
        if root_meta.get("mimeType") == "application/vnd.google-apps.shortcut":
            target_id = root_meta.get("shortcutDetails", {}).get("targetId")
            if target_id:
                folder_id = target_id
    except Exception:
        pass

    if folder_id in visited_folder_ids:
        return
    visited_folder_ids.add(folder_id)

    page_token = None
    while True:
        try:
            results = (
                drive_service.files()
                .list(
                    q=f"'{folder_id}' in parents and trashed = false",
                    fields="nextPageToken, files(id, name, mimeType, size, shortcutDetails)",
                    pageSize=100,
                    pageToken=page_token,
                    supportsAllDrives=True,
                    includeItemsFromAllDrives=True,
                )
                .execute()
            )
        except Exception as exc:
            sys.stderr.write(f"Aviso: Erro ao listar pasta no Drive ({folder_id}): {exc}\n")
            break

        files = results.get("files", [])
        for item in files:
            name = item.get("name", "")
            if name.startswith(".") or name.startswith("~$") or name.endswith(".tmp"):
                continue

            mime_type = item.get("mimeType", "")
            item_id = item["id"]

            # Tratamento transparente de atalhos (shortcuts)
            if mime_type == "application/vnd.google-apps.shortcut":
                shortcut_details = item.get("shortcutDetails", {})
                target_id = shortcut_details.get("targetId")
                target_mime = shortcut_details.get("targetMimeType")
                if not target_id:
                    continue
                item_id = target_id
                mime_type = target_mime

            # Tratamento de subdiretórios
            if mime_type == "application/vnd.google-apps.folder":
                if recursive:
                    sub_path = f"{base_rel_path}/{name}" if base_rel_path else name
                    yield from scan_gdrive_collection(
                        drive_service=drive_service,
                        folder_id=item_id,
                        base_rel_path=sub_path,
                        max_file_size=max_file_size,
                        recursive=recursive,
                        visited_folder_ids=visited_folder_ids,
                    )
                continue

            # Ignora documentos nativos Workspace que não são binários estáticos
            if mime_type.startswith("application/vnd.google-apps."):
                continue

            file_size = int(item.get("size", 0)) if item.get("size") else 0
            if file_size > max_file_size:
                sys.stderr.write(
                    f"Aviso: Arquivo no Drive excede o teto ({file_size} > {max_file_size} bytes): {name}\n"
                )
                continue

            rel_path = f"{base_rel_path}/{name}" if base_rel_path else name
            ext = Path(name).suffix.lower()

            yield {
                "drive_file_id": item_id,
                "file_name": name,
                "relative_path": rel_path,
                "extension": ext,
                "mime_type": mime_type or "application/octet-stream",
                "size_bytes": file_size,
            }

        page_token = results.get("nextPageToken")
        if not page_token:
            break


def load_golden_set_config(inventory_path: Path, target_set: str) -> Dict[str, Any]:
    """
    Carrega a configuração canônica de um Golden Set a partir do inventário validado.
    Suporta 'GS-01', 'GS-02', 'GS-03', 'canonical', 'root' ou nomes completos.
    """
    if not inventory_path.exists():
        raise FileNotFoundError(f"Inventário não encontrado em {inventory_path}")

    with open(inventory_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    target_lower = target_set.lower().strip()

    if target_lower in ("canonical", "root", "acervo_canonico"):
        root_info = data.get("canonical_drive_root", {})
        folder_id = root_info.get("folder_id")
        if not folder_id:
            raise KeyError("canonical_drive_root.folder_id não configurado no inventário")
        return {
            "name": root_info.get("name", "Acervo_Golden_Sets_Canonico"),
            "gdrive_folder_id": folder_id,
            "codigo_empreendimento": "CANONICAL-ROOT",
            "source_tag": "gdrive_acervo_golden_sets_canonico",
        }

    projects = data.get("projects", {})
    for proj_key, proj_data in projects.items():
        if (
            target_lower in proj_key.lower()
            or target_lower == proj_data.get("codigo_empreendimento", "").lower()
        ):
            folder_id = proj_data.get("drive_shortcut_id") or proj_data.get("drive_folder_id")
            return {
                "name": proj_data.get("name"),
                "gdrive_folder_id": folder_id,
                "codigo_empreendimento": proj_data.get("codigo_empreendimento"),
                "source_tag": f"gdrive_{proj_key}",
                "sector": proj_data.get("sector"),
                "state": proj_data.get("state"),
            }

    raise KeyError(f"Golden Set '{target_set}' não localizado no inventário {inventory_path}")


class LakehouseIngestor:
    """
    Orquestrador determinístico de ingestão para o Data Lakehouse.
    Suporta ingestão a partir de sistema de arquivos local ou diretamente do Google Drive via streaming.
    """

    def __init__(
        self,
        bucket_name: str = CANONICAL_BUCKET,
        dataset_name: str = CANONICAL_DATASET,
        dry_run: bool = False,
        storage_client: Any = None,
        bq_client: Any = None,
        drive_service: Any = None,
    ):
        self.bucket_name = bucket_name
        self.dataset_name = dataset_name
        self.dry_run = dry_run
        self.storage_client = storage_client
        self.bq_client = bq_client
        self.drive_service = drive_service

        # Conjuntos de controle em memória para deduplicação durante a execução
        self.seen_hashes: Set[str] = set()
        self.uploaded_uris: Dict[str, str] = {}
        self.records_processed: List[Dict[str, Any]] = []
        self.errors_count: int = 0

    def _init_clients_if_needed(self):
        """Inicializa clientes oficiais do GCP via ADC se não estiver em modo dry-run."""
        if self.dry_run:
            return

        if self.storage_client is None:
            try:
                from google.cloud import storage

                self.storage_client = storage.Client()
            except Exception as e:
                raise RuntimeError(f"Falha ao instanciar google-cloud-storage: {e}")

        if self.bq_client is None:
            try:
                from google.cloud import bigquery

                self.bq_client = bigquery.Client()
            except Exception as e:
                raise RuntimeError(f"Falha ao instanciar google-cloud-bigquery: {e}")

    def _init_drive_service_if_needed(self):
        """Inicializa cliente da API Google Drive v3 via ADC se necessário."""
        if self.drive_service is not None:
            return
        try:
            import google.auth
            from googleapiclient.discovery import build

            try:
                credentials, _ = google.auth.default(
                    scopes=[
                        "https://www.googleapis.com/auth/drive.readonly",
                        "https://www.googleapis.com/auth/cloud-platform",
                    ]
                )
            except Exception:
                credentials, _ = google.auth.default()
            self.drive_service = build(
                "drive", "v3", credentials=credentials, cache_discovery=False
            )
        except Exception as e:
            if not self.dry_run:
                raise RuntimeError(f"Falha ao instanciar Google Drive API v3: {e}")
            else:
                sys.stderr.write(f"Aviso: Drive API v3 não disponível em dry-run: {e}\n")

    def ingest_file(
        self,
        file_info: Dict[str, Any],
        source_tag: str,
        empreendimento: Optional[str] = None,
        condicionante: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Ingere um único arquivo (local ou streaming do Google Drive):
        1. Calcula SHA-256 via streaming fixo (sem gravar em disco para arquivos Drive).
        2. Determina URI de destino imutável (reutiliza URI do objeto existente se duplicata).
        3. Realiza upload com if_generation_match=0 (ou simula em dry-run).
        4. Registra no catálogo analítico BigQuery.
        """
        is_gdrive = "drive_file_id" in file_info
        stream_buf: Optional[io.BytesIO] = None

        if is_gdrive:
            # Ingestão a partir do Google Drive (Zero Disk Footprint)
            if "stream_data" in file_info:
                stream_buf = io.BytesIO(file_info["stream_data"])
                sha256_hash, calculated_size = compute_sha256_from_stream(stream_buf)
            elif "mock_sha256" in file_info:
                sha256_hash = file_info["mock_sha256"]
                calculated_size = file_info.get("size_bytes", 0)
                stream_buf = io.BytesIO(b"")
            elif self.dry_run and self.drive_service is None:
                # Simulação pura sem cliente de Drive ativo
                sha256_hash = hashlib.sha256(file_info["file_name"].encode("utf-8")).hexdigest()
                calculated_size = file_info.get("size_bytes", 0)
                stream_buf = io.BytesIO(b"")
            else:
                self._init_drive_service_if_needed()
                from googleapiclient.http import MediaIoBaseDownload

                stream_buf = io.BytesIO()
                request = self.drive_service.files().get_media(fileId=file_info["drive_file_id"])
                downloader = MediaIoBaseDownload(stream_buf, request, chunksize=CHUNK_SIZE)
                done = False
                while not done:
                    status, done = downloader.next_chunk()
                sha256_hash, calculated_size = compute_sha256_from_stream(stream_buf)
        else:
            # Ingestão a partir de arquivo local
            full_path: Path = file_info["local_path"]
            sha256_hash, calculated_size = compute_sha256_streaming(full_path)

        is_duplicate = sha256_hash in self.seen_hashes

        if is_duplicate and sha256_hash in self.uploaded_uris:
            target_gcs_uri = self.uploaded_uris[sha256_hash]
            target_object_name = target_gcs_uri.replace(f"gs://{self.bucket_name}/", "")
        else:
            target_object_name = f"{CANONICAL_PREFIX}/{sha256_hash}{file_info['extension']}"
            target_gcs_uri = f"gs://{self.bucket_name}/{target_object_name}"
            self.uploaded_uris[sha256_hash] = target_gcs_uri

        now_iso = datetime.now(timezone.utc).isoformat()
        self.seen_hashes.add(sha256_hash)

        record = {
            "sha256": sha256_hash,
            "target_gcs_uri": target_gcs_uri,
            "file_name": file_info["file_name"],
            "relative_path": file_info["relative_path"],
            "size_bytes": calculated_size,
            "extension": file_info["extension"],
            "mime_type": file_info["mime_type"],
            "source_tag": source_tag,
            "empreendimento": empreendimento or "UNKNOWN",
            "condicionante": condicionante or "UNKNOWN",
            "ingested_at": now_iso,
            "is_deduplicated": is_duplicate,
            "upload_status": "SKIPPED_DEDUPLICATED" if is_duplicate else "PENDING",
        }

        if self.dry_run:
            if not is_duplicate:
                record["upload_status"] = "DRY_RUN_OK"
            self.records_processed.append(record)
            if stream_buf is not None:
                stream_buf.close()
            return record

        self._init_clients_if_needed()

        # Upload para GCS apenas se não for duplicado neste lote
        if not is_duplicate:
            try:
                bucket = self.storage_client.bucket(self.bucket_name)
                blob = bucket.blob(target_object_name)

                if is_gdrive:
                    assert stream_buf is not None
                    stream_buf.seek(0)
                    blob.upload_from_file(
                        stream_buf,
                        content_type=file_info["mime_type"],
                        if_generation_match=0,
                    )
                else:
                    blob.upload_from_filename(
                        str(file_info["local_path"]),
                        content_type=file_info["mime_type"],
                        if_generation_match=0,
                    )
                record["upload_status"] = "UPLOADED"
            except Exception as exc:
                if "412" in str(exc) or "Precondition" in str(exc):
                    record["upload_status"] = "ALREADY_EXISTS_IN_GCS"
                else:
                    record["upload_status"] = f"ERROR: {exc}"
                    self.errors_count += 1
                    sys.stderr.write(f"Erro no upload de {file_info['file_name']}: {exc}\n")

        if stream_buf is not None:
            stream_buf.close()

        # Registro no BigQuery
        try:
            table_ref = f"{self.dataset_name}.{CATALOG_TABLE}"
            errors = self.bq_client.insert_rows_json(table_ref, [record])
            if errors:
                record["bq_status"] = f"BQ_INSERT_ERRORS: {errors}"
                self.errors_count += 1
            else:
                record["bq_status"] = "BQ_INSERT_OK"
        except Exception as exc:
            record["bq_status"] = f"BQ_ERROR: {exc}"
            self.errors_count += 1

        self.records_processed.append(record)
        return record

    def run_batch(
        self,
        base_path: Optional[Path] = None,
        gdrive_folder_id: Optional[str] = None,
        source_tag: str = "gdrive_biolaw_mastersetup2",
        empreendimento: Optional[str] = None,
        condicionante: Optional[str] = None,
        limit: int = DEFAULT_BATCH_LIMIT,
        max_file_size: int = DEFAULT_MAX_FILE_SIZE_BYTES,
    ) -> Dict[str, Any]:
        """
        Executa a ingestão de um lote completo a partir de caminho local ou Google Drive.
        """
        if gdrive_folder_id:
            if not self.dry_run or self.drive_service is not None:
                self._init_drive_service_if_needed()
            files = list(
                scan_gdrive_collection(
                    drive_service=self.drive_service,
                    folder_id=gdrive_folder_id,
                    max_file_size=max_file_size,
                )
            )
        elif base_path:
            files = list(scan_local_collection(base_path, max_file_size))
        else:
            raise ValueError("É obrigatório fornecer 'base_path' ou 'gdrive_folder_id'.")

        total_scanned = len(files)
        batch_files = files[:limit]

        for file_info in batch_files:
            self.ingest_file(
                file_info=file_info,
                source_tag=source_tag,
                empreendimento=empreendimento,
                condicionante=condicionante,
            )

        unique_hashes = {r["sha256"] for r in self.records_processed}
        total_bytes = sum(r["size_bytes"] for r in self.records_processed)
        unique_bytes = sum(
            r["size_bytes"] for r in self.records_processed if not r["is_deduplicated"]
        )

        return {
            "summary": {
                "total_files_scanned": total_scanned,
                "batch_processed_count": len(self.records_processed),
                "unique_objects_count": len(unique_hashes),
                "deduplicated_count": len(self.records_processed) - len(unique_hashes),
                "total_bytes_processed": total_bytes,
                "unique_bytes_uploaded": unique_bytes,
                "savings_bytes": total_bytes - unique_bytes,
                "errors_count": self.errors_count,
                "dry_run": self.dry_run,
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            },
            "records": self.records_processed,
        }


def main():
    parser = argparse.ArgumentParser(
        description="Ingestor Canônico do Acervo para o Data Lakehouse (Biolaw)"
    )
    parser.add_argument(
        "--path",
        type=Path,
        default=None,
        help="Caminho do acervo de arquivos a ingerir (opcional se --gdrive-folder-id ou --golden-set for fornecido)",
    )
    parser.add_argument(
        "--gdrive-folder-id",
        type=str,
        default=None,
        help="ID da pasta ou atalho no Google Drive para ingestão streaming direta",
    )
    parser.add_argument(
        "--golden-set",
        type=str,
        default=None,
        help="Código do Golden Set (ex: GS-01, GS-02, GS-03, canonical)",
    )
    parser.add_argument(
        "--inventory-path",
        type=Path,
        default=DEFAULT_INVENTORY_PATH,
        help=f"Caminho para o inventário dos Golden Sets (padrão: {DEFAULT_INVENTORY_PATH})",
    )
    parser.add_argument(
        "--source-tag",
        type=str,
        default=None,
        help="Tag de identificação da fonte de origem dos arquivos",
    )
    parser.add_argument(
        "--empreendimento",
        type=str,
        default=None,
        help="Código identificador do empreendimento ambiental",
    )
    parser.add_argument(
        "--condicionante",
        type=str,
        default="COND-ESP-01",
        help="Código identificador da condicionante ambiental vinculada",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_BATCH_LIMIT,
        help=f"Limite de arquivos a processar por lote (padrão: {DEFAULT_BATCH_LIMIT})",
    )
    parser.add_argument(
        "--max-file-size",
        type=int,
        default=DEFAULT_MAX_FILE_SIZE_BYTES,
        help=f"Teto em bytes por arquivo (padrão: {DEFAULT_MAX_FILE_SIZE_BYTES} - 64 MiB)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Executa o processamento em modo simulação (sem upload e sem inserção)",
    )
    parser.add_argument(
        "--output-json",
        type=Path,
        default=None,
        help="Caminho opcional para exportar o relatório do lote em JSON",
    )

    args = parser.parse_args()

    gdrive_folder_id = args.gdrive_folder_id
    empreendimento = args.empreendimento
    source_tag = args.source_tag

    # Se um Golden Set foi especificado, carrega metadados canônicos do inventário
    if args.golden_set:
        try:
            cfg = load_golden_set_config(args.inventory_path, args.golden_set)
            gdrive_folder_id = gdrive_folder_id or cfg.get("gdrive_folder_id")
            empreendimento = empreendimento or cfg.get("codigo_empreendimento")
            source_tag = source_tag or cfg.get("source_tag")
            print(f"Golden Set selecionado: {cfg.get('name')} ({args.golden_set})")
            print(f"  Drive ID: {gdrive_folder_id}")
            print(f"  Empreendimento: {empreendimento}")
        except Exception as exc:
            parser.error(f"Erro ao carregar Golden Set '{args.golden_set}': {exc}")

    # Fallbacks de parâmetros padrão
    empreendimento = empreendimento or "EOL-RS-002"
    source_tag = source_tag or "gdrive_biolaw_mastersetup2"

    if not args.path and not gdrive_folder_id:
        parser.error(
            "É obrigatório especificar ao menos --path, --gdrive-folder-id ou --golden-set."
        )

    ingestor = LakehouseIngestor(dry_run=args.dry_run)
    result = ingestor.run_batch(
        base_path=args.path,
        gdrive_folder_id=gdrive_folder_id,
        source_tag=source_tag,
        empreendimento=empreendimento,
        condicionante=args.condicionante,
        limit=args.limit,
        max_file_size=args.max_file_size,
    )

    summary = result["summary"]
    summary_str = json.dumps(summary, indent=2, ensure_ascii=False)
    print("=== RELATÓRIO DE INGESTÃO DO DATA LAKEHOUSE ===")
    print(summary_str)

    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        with open(args.output_json, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2, ensure_ascii=False)
        print(f"Relatório detalhado salvo em: {args.output_json}")

    if summary.get("errors_count", 0) > 0:
        sys.stderr.write(f"ERRO: Lote concluído com {summary['errors_count']} falha(s).\n")
        sys.exit(1)


if __name__ == "__main__":
    main()
