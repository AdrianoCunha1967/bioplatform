#!/usr/bin/env bash
# ==============================================================================
# 04-setup-n8n.sh — Provisionamento do stack n8n na VPS Hostinger (srv2094389)
# ==============================================================================
# Execução recomendada sob o usuário: biodev
# ==============================================================================

set -euo pipefail

echo "=== [1/4] Verificando Diretrizes de Segurança Multiagente ==="
# Trava de segurança: porta 54329 é intocável (aiops)
if netstat -tuln 2>/dev/null | grep -q ":54329 "; then
    echo "✔ Porta 54329 em uso pelo processo aiops. Isolamento confirmado."
fi

echo "=== [2/4] Criando Diretório de Dados Persistentes do n8n ==="
N8N_DIR="${HOME}/volumes/n8n_data"
mkdir -p "${N8N_DIR}"
# O container do n8n roda como usuário node (uid 1000)
chmod 700 "${N8N_DIR}"

echo "=== [3/4] Validando Arquivo de Configuração (.env) ==="
ENV_FILE="$(dirname "$0")/../.env.n8n"
if [ ! -f "${ENV_FILE}" ]; then
    echo "Gerando template de configuração em ${ENV_FILE}..."
    FRESH_KEY=$(openssl rand -hex 32)
    cat <<EOF > "${ENV_FILE}"
# BioPlatform_ n8n VPS Environment
N8N_ENCRYPTION_KEY=${FRESH_KEY}
N8N_WEBHOOK_URL=http://127.0.0.1:5678/
N8N_DATA_HOST_DIR=${N8N_DIR}
BIOPLATFORM_MCP_SSE_URL=http://127.0.0.1:8088/mcp
BIOPLATFORM_PG_PORT=54330
EOF
    chmod 600 "${ENV_FILE}"
    echo "✔ Arquivo .env.n8n criado com chave criptográfica gerada com sucesso."
else
    echo "✔ Arquivo .env.n8n existente mantido."
fi

echo "=== [4/4] Verificando Conectividade com Banco Semântico (54330) ==="
if nc -z 127.0.0.1 54330 2>/dev/null; then
    echo "✔ PostgreSQL pgvector respondendo na porta 54330."
else
    echo "⚠ Aviso: PostgreSQL na porta 54330 não detectado no momento. Verifique docker-compose.yml principal."
fi

echo "=== Provisionamento Concluído ==="
echo "Para iniciar o stack n8n local: docker compose -f deploy/vps/docker-compose.n8n.yml --env-file deploy/vps/.env.n8n up -d"
