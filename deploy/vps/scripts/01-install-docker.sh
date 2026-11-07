#!/usr/bin/env bash
# ==============================================================================
# 01-install-docker.sh
# ==============================================================================
# Instalação canônica e padronizada do Docker Engine e Compose Plugin (Debian/Ubuntu).
# ==============================================================================
set -euo pipefail

if command -v docker >/dev/null 2>&1; then
    echo "Docker ja instalado: $(docker --version)"
    exit 0
fi

echo "=== Instalando dependencias previas ==="
apt-get update
apt-get install -y ca-certificates curl gnupg lsb-release

echo "=== Detectando distribuicao Linux ==="
if [ -f /etc/os-release ]; then
    . /etc/os-release
    OS_ID="${ID:-debian}"
else
    OS_ID="debian"
fi

case "${OS_ID}" in
    debian)
        DOCKER_URL="https://download.docker.com/linux/debian"
        ;;
    ubuntu)
        DOCKER_URL="https://download.docker.com/linux/ubuntu"
        ;;
    *)
        echo "Erro: Distribuicao '${OS_ID}' nao suportada. Suportados apenas: debian, ubuntu." >&2
        exit 1
        ;;
esac

echo "=== Configurando chave GPG oficial do Docker (${OS_ID}) ==="
install -m 0755 -d /etc/apt/keyrings
curl -fsSL "${DOCKER_URL}/gpg" | gpg --dearmor -o /etc/apt/keyrings/docker.gpg
chmod a+r /etc/apt/keyrings/docker.gpg

echo "=== Configurando repositorio APT do Docker ==="
DISTRO_CODENAME="$(lsb_release -cs 2>/dev/null || echo "${VERSION_CODENAME:-bookworm}")"
echo \
  "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] ${DOCKER_URL} \
  ${DISTRO_CODENAME} stable" | tee /etc/apt/sources.list.d/docker.list > /dev/null

echo "=== Instalando Docker Engine, CLI e Compose Plugin ==="
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

systemctl enable docker
systemctl start docker

# Se existir o usuario biodev, adiciona ao grupo docker
if id "biodev" >/dev/null 2>&1; then
    usermod -aG docker biodev
    echo "Usuario biodev adicionado ao grupo docker."
fi

echo "Docker instalado com sucesso!"
docker --version
docker compose version
