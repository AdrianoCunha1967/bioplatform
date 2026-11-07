# Infraestrutura da VPS Hostinger (`srv2094389`) — BioPlatform_

## 1. Topologia e Isolamento de Serviços

- **Host**: `srv2094389.hstgr.cloud` (`179.197.81.131`)
- **Usuário Canônico**: `biodev` em `/home/biodev/workspace/bioplatform`

### Regras Críticas de Rede e Portas
| Porta Local | Serviço / Proprietário | Protocolo | Exposição Externa | Ação Permitida |
|---|---|---|---|---|
| `54329` | `aiops` (Rootless Dockerd) | TCP / PostgreSQL | **BLOQUEADA** | **NUNCA TOCAR / NÃO CONECTAR** |
| `54330` | `bioplatform-pgvector-v2` | TCP / PostgreSQL 17 + pgvector | **BLOQUEADA** (127.0.0.1) | Acesso local de agentes e toolbox |
| `18867` | Drive Broker (`drive_vps`) | HTTP / Gunicorn | **BLOQUEADA** (127.0.0.1) | Adapter de documentos |
| `22` | OpenSSH Server | TCP / SSH | Aberta (com chave pública) | Administração remota |

---

## 2. Passo a Passo de Setup

### Passo 1: Hardening do SO e Firewall
```bash
sudo bash deploy/vps/scripts/00-system-hardening.sh
```

### Passo 2: Provisionar Armazenamento Persistente
```bash
bash deploy/vps/scripts/02-provision-storage.sh
```

### Passo 3: Configurar Variáveis de Ambiente
Copie o template e preencha as senhas:
```bash
cp deploy/vps/.env.example /home/biodev/.config/biolaw/.env.local
chmod 600 /home/biodev/.config/biolaw/.env.local
```

### Passo 4: Subir o Container PostgreSQL 17 + pgvector
```bash
cd deploy/vps
docker compose --env-file /home/biodev/.config/biolaw/.env.local up -d
docker compose ps
```

### Passo 5: Configurar GitHub Actions Runner (Automação sem Terminal)
```bash
bash deploy/vps/scripts/03-setup-github-runner.sh
```

---

## 3. Rotinas Operacionais e Recuperação (Gate 5)

### Executar Snapshot de Backup
```bash
bash deploy/vps/scripts/99-backup-snapshot.sh
```
Os arquivos são compactados com Gzip e indexados com hash SHA-256 em `/home/biodev/volumes/backups/pgvector/`.
