#!/usr/bin/env bash
# ==============================================================================
# 00-system-hardening.sh
# ==============================================================================
# Hardening do Sistema Operacional Linux na VPS Hostinger (srv2094389).
# - Isolamento de permissões entre 'biodev' e 'aiops'.
# - Configuração de Firewall UFW: permite apenas SSH e bloqueia portas de banco.
# ==============================================================================
set -euo pipefail

echo "=== [1/3] Verificando e Configurando UFW Firewall ==="
if command -v ufw >/dev/null 2>&1; then
    # Política padrão: nega entrada, permite saída
    ufw default deny incoming
    ufw default allow outgoing

    # Permite SSH
    ufw allow 22/tcp comment 'SSH Padrao'

    # Garante que as portas locais de banco NUNCA fiquem expostas na internet
    ufw deny 54329/tcp comment 'Bloqueio Externo aiops rootless'
    ufw deny 54330/tcp comment 'Bloqueio Externo bioplatform pgvector'

    # Ativa UFW de forma não-interativa
    ufw --force enable
    ufw status verbose
    echo "Firewall configurado com sucesso."
else
    echo "Aviso: UFW nao encontrado. Instale com: apt-get install -y ufw"
fi

echo "=== [2/3] Isolamento de Permissoes nos Homes dos Usuarios ==="
# biodev home restrito
if id "biodev" >/dev/null 2>&1; then
    chmod 750 /home/biodev
    echo "Permissoes de /home/biodev ajustadas para 750."
fi

# aiops home isolado
if id "aiops" >/dev/null 2>&1; then
    chmod 750 /home/aiops
    echo "Permissoes de /home/aiops ajustadas para 750."
fi

echo "=== [3/3] Parametros de Kernel e Seguranca de Rede ==="
SYSCTL_CONF="/etc/sysctl.d/99-bioplatform-security.conf"
if [ -d "/etc/sysctl.d" ] && [ "$(id -u)" -eq 0 ]; then
    cat <<'EOF' > "$SYSCTL_CONF"
# Protecao contra IP spoofing
net.ipv4.conf.all.rp_filter = 1
net.ipv4.conf.default.rp_filter = 1

# Nao aceita pacotes de redirecionamento ICMP
net.ipv4.conf.all.accept_redirects = 0
net.ipv4.conf.default.accept_redirects = 0

# Protecao contra SYN Flood
net.ipv4.tcp_syncookies = 1

# Desabilita IP Source Routing
net.ipv4.conf.all.accept_source_route = 0
EOF
    sysctl --system >/dev/null 2>&1 || true
    echo "Parametros de seguranca de rede aplicados via sysctl."
fi

echo "Hardening concluido com sucesso!"
