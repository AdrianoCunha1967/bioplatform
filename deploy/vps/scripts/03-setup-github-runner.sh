#!/usr/bin/env bash
# ==============================================================================
# 03-setup-github-runner.sh
# ==============================================================================
# Provisionamento de um GitHub Actions Self-Hosted Runner na VPS (srv2094389).
# Objetivo: Permitir despacho e automação contínua de tarefas (Lakehouse,
# testes de integração, banco) diretamente pelo GitHub, sem atrito manual.
# ==============================================================================
set -euo pipefail

RUNNER_DIR="/home/biodev/actions-runner"
RUNNER_VERSION="2.321.0"
REPO_URL="https://github.com/gscunha-22/bioplatform"

echo "=== Configurando GitHub Actions Runner para ${REPO_URL} ==="

if [ -d "${RUNNER_DIR}" ] && [ -f "${RUNNER_DIR}/run.sh" ]; then
    echo "Runner ja parece estar configurado em ${RUNNER_DIR}."
    echo "Para verificar status do servico: sudo ${RUNNER_DIR}/svc.sh status"
    exit 0
fi

mkdir -p "${RUNNER_DIR}"
cd "${RUNNER_DIR}"

echo "=== [1/4] Baixando pacote oficial do runner v${RUNNER_VERSION} ==="
ARCH="x64"
ASSET_NAME="actions-runner-linux-${ARCH}-${RUNNER_VERSION}.tar.gz"
curl -o "${ASSET_NAME}" -L "https://github.com/actions/runner/releases/download/v${RUNNER_VERSION}/${ASSET_NAME}"

echo "=== [2/4] Extraindo pacote ==="
tar xzf "./${ASSET_NAME}"
rm -f "./${ASSET_NAME}"

echo "=== [3/4] Instalando dependencias do runner ==="
if [ "$(id -u)" -eq 0 ]; then
    ./bin/installdependencies.sh
else
    sudo ./bin/installdependencies.sh
fi

echo "=== [4/4] Proximos Passos para Ativacao ==="
echo "1. Obtenha o token de registro no GitHub (Settings -> Actions -> Runners -> New runner) ou via gh CLI:"
echo "   gh api -X POST repos/gscunha-22/bioplatform/actions/runners/registration-token --jq .token"
echo "2. Execute a configuracao:"
echo "   ./config.sh --url ${REPO_URL} --token <SEU_TOKEN_AQUI> --name vps-srv2094389 --labels vps,hostinger,biodev --unattended"
echo "3. Instale e inicie como servico systemd:"
echo "   sudo ./svc.sh install biodev"
echo "   sudo ./svc.sh start"
echo "Pronto! A VPS passara a executar workflows do GitHub Actions de forma 100% autonoma."
