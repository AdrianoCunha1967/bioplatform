#!/usr/bin/env bash
# ==============================================================================
# 02-provision-storage.sh
# ==============================================================================
# Provisionamento da árvore de volumes persistentes para a BioPlatform na VPS.
# ==============================================================================
set -euo pipefail

BASE_DIR="/home/biodev"
VOLUMES_DIR="${BASE_DIR}/volumes"
SECRETS_DIR="${BASE_DIR}/.config/biolaw"

echo "=== Criando diretorios persistentes em ${VOLUMES_DIR} ==="
mkdir -p "${VOLUMES_DIR}/pgvector_data"
mkdir -p "${VOLUMES_DIR}/backups/pgvector"
mkdir -p "${VOLUMES_DIR}/logs"
mkdir -p "${SECRETS_DIR}"

# Permissões rigorosas
chmod 700 "${VOLUMES_DIR}/pgvector_data"
chmod 700 "${VOLUMES_DIR}/backups"
chmod 700 "${SECRETS_DIR}"

if id "biodev" >/dev/null 2>&1; then
    chown -R biodev:biodev "${VOLUMES_DIR}"
    chown -R biodev:biodev "${SECRETS_DIR}"
fi

echo "Estrutura de armazenamento provisionada com permissoes restritas (0700)."
ls -la "${VOLUMES_DIR}"
