#!/usr/bin/env bash
# ==============================================================================
# 99-backup-snapshot.sh
# ==============================================================================
# Executa dump determinístico e compactado do banco semântico na VPS.
# - Conecta em 127.0.0.1:54330.
# - Gera arquivo .sql.gz com SHA-256 em /home/biodev/volumes/backups/pgvector/.
# - Aplica rotação automática mantendo os últimos 7 backups.
# ==============================================================================
set -euo pipefail

BACKUP_DIR="${PG_BACKUP_DIR:-/home/biodev/volumes/backups/pgvector}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DB_NAME="${POSTGRES_DB:-bioplatform_semantic}"
DB_USER="${POSTGRES_USER:-biodev_admin}"
DB_PORT="${POSTGRES_PORT:-54330}"
DB_HOST="127.0.0.1"

mkdir -p "${BACKUP_DIR}"
chmod 700 "${BACKUP_DIR}"

DUMP_FILE="${BACKUP_DIR}/dump_${DB_NAME}_${TIMESTAMP}.sql.gz"

echo "=== Iniciando Backup de ${DB_NAME} em ${DUMP_FILE} ==="

if command -v docker >/dev/null 2>&1 && docker ps --format '{{.Names}}' | grep -q 'bioplatform-pgvector-v2'; then
    # Executa dump direto via container
    docker exec -e PGPASSWORD="${POSTGRES_PASSWORD:-}" bioplatform-pgvector-v2 \
        pg_dump -U "${DB_USER}" -d "${DB_NAME}" --clean --if-exists | gzip -9 > "${DUMP_FILE}"
else
    # Executa via cliente local se pg_dump estiver presente
    PGPASSWORD="${POSTGRES_PASSWORD:-}" pg_dump -h "${DB_HOST}" -p "${DB_PORT}" -U "${DB_USER}" -d "${DB_NAME}" --clean --if-exists | gzip -9 > "${DUMP_FILE}"
fi

chmod 600 "${DUMP_FILE}"

# Gera manifesto de integridade SHA-256
sha256sum "${DUMP_FILE}" > "${DUMP_FILE}.sha256"

echo "Backup concluido com sucesso! SHA-256: $(cat "${DUMP_FILE}.sha256")"

# Rotação: manter últimos 7 backups
find "${BACKUP_DIR}" -type f -name "dump_*.sql.gz*" -mtime +7 -delete || true
echo "Rotacao de snapshots concluida."
