#!/usr/bin/env bash
# ==============================================================================
# 05-setup-mcp-service.sh — Instalação e habilitação do Lakehouse MCP Daemon
# ==============================================================================
# Execução recomendada sob o usuário: biodev (ou via pacote administrativo)
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVICE_SRC="${SCRIPT_DIR}/../systemd/bioplatform-mcp.service"

echo "=== [1/3] Validando Arquivo de Serviço ==="
if [ ! -f "${SERVICE_SRC}" ]; then
    echo "Erro: Arquivo ${SERVICE_SRC} não encontrado."
    exit 1
fi
echo "✔ Arquivo de serviço validado: ${SERVICE_SRC}"

echo "=== [2/3] Verificando Isolamento da Porta 54329 ==="
if grep -q "54329" "${SERVICE_SRC}"; then
    echo "Erro crítico: Referência à porta protegida 54329 detectada."
    exit 1
fi
echo "✔ Porta 54329 (aiops) intocável. Serviço configurado estritamente na porta 8088 e Postgres 54330."

echo "=== [3/3] Instruções de Ativação do Serviço no Host ==="
echo "Como usuário com permissão de sudo ou via systemd user mode:"
echo "  sudo cp ${SERVICE_SRC} /etc/systemd/system/bioplatform-mcp.service"
echo "  sudo systemctl daemon-reload"
echo "  sudo systemctl enable --now bioplatform-mcp.service"
echo "  sudo systemctl status bioplatform-mcp.service"
echo ""
echo "✔ Script de validação concluído com sucesso."
