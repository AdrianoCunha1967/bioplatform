// hostinger-gate.mjs - PreToolUse gate: so deixa passar operacoes Hostinger de LEITURA (allowlist explicita).
// Rascunho de IA para revisao humana.
// Excecao de uso unico (aprovo do dono por ID): arquivo hostinger-gate.allow-once.json ao lado deste script:
//   {"operations": ["vps_snapshots_create"], "expires": "2026-01-15T18:00:00Z", "reason": "A-00 aprovado no chat (exemplo)"}
// Cada operacao listada passa UMA vez antes de expirar e e removida do arquivo; tudo fica em hostinger-gate.log.
// A excecao e RECUSADA (exit 2, arquivo mantido como evidencia, log "EXCECAO recusada") quando:
//   - expires fica mais de 2 h a frente do momento da chamada (teto de validade); ou
//   - reason nao comeca com um ID de aprovacao no padrao /^(A|U|T)-\d+/ (ex.: "A-00 ...").
// O gate confere so o FORMATO do ID, nao se a aprovacao existe: o arquivo nao e controle de integridade (README, limite h).
import { readFileSync, writeFileSync, appendFileSync, unlinkSync, existsSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const ALLOW = new Set([
  'vps_virtual-machines_list', 'vps_virtual-machines_get', 'vps_virtual-machines_metrics',
  'vps_firewall_list', 'vps_firewall_get', 'vps_backups_list', 'vps_snapshots_get',
  'vps_ssh-keys_list-virtual-machine', 'vps_actions_list', 'vps_docker_list',
  'vps_monarx_scan-metrics', 'vps_data-centers_list', 'vps_templates_list',
  'billing_subscriptions_list',
]);
const MAX_TTL_MS = 2 * 3600_000;          // teto: expires no maximo 2 h a frente de agora
const APPROVAL_ID = /^(A|U|T)-\d+/;        // reason precisa comecar com o ID da aprovacao registrada
const here = dirname(fileURLToPath(import.meta.url));
const ONCE = join(here, 'hostinger-gate.allow-once.json');
const LOG = join(here, 'hostinger-gate.log');
const log = (msg) => { try { appendFileSync(LOG, new Date().toISOString() + ' ' + msg + '\n'); } catch {} };

let raw = '';
for await (const chunk of process.stdin) raw += chunk;
let ev;
try { ev = JSON.parse(raw); } catch { console.error('hostinger-gate: entrada invalida'); process.exit(2); }
const name = String(ev.tool_name || '');
const inp = ev.tool_input || {};
let ops;
if (name.endsWith('__multi-execute')) ops = (Array.isArray(inp.steps) ? inp.steps : []).map((s) => s && s.operation);
else if (name.endsWith('__execute')) ops = [inp.operation];
else process.exit(0); // search ou outra ferramenta: sem objecao

let bad = ops.filter((o) => !ALLOW.has(o));
if (bad.length > 0 && existsSync(ONCE)) {
  try {
    const once = JSON.parse(readFileSync(ONCE, 'utf8'));
    const now = Date.now();
    const exp = Date.parse(once.expires || '');
    const valid = exp > now;
    const capped = valid && exp - now <= MAX_TTL_MS;
    const hasId = APPROVAL_ID.test(typeof once.reason === 'string' ? once.reason : '');
    // lista com repeticoes = numero de usos permitidos por operacao
    const granted = Array.isArray(once.operations) ? [...once.operations] : [];
    const ok = valid && capped && hasId && bad.every((o) => { const i = granted.indexOf(o); if (i < 0) return false; granted.splice(i, 1); return true; });
    if (valid && !capped) {
      log('EXCECAO recusada: expires acima do teto de 2 h: ' + JSON.stringify(String(once.expires)));
    } else if (valid && !hasId) {
      log('EXCECAO recusada: reason sem ID de aprovacao no inicio (padrao A-, U- ou T- seguido de numero)');
    } else if (ok) {
      log('EXCECAO usada: ' + bad.join(', ') + ' | motivo: ' + (once.reason || '?'));
      if (granted.length === 0) unlinkSync(ONCE);
      else writeFileSync(ONCE, JSON.stringify({ ...once, operations: granted }, null, 2));
      bad = [];
    } else if (!valid) {
      unlinkSync(ONCE);
      log('EXCECAO expirada e removida');
    }
  } catch (e) { log('EXCECAO ilegivel: ' + e.message); }
}
if (ops.length === 0 || bad.length > 0) {
  log('BLOQUEADO: ' + (bad.map(String).join(', ') || '(vazio)'));
  console.error('hostinger-gate: bloqueado (fora da allowlist de leitura): ' + (bad.map(String).join(', ') || '(vazio)'));
  process.exit(2);
}
process.exit(0);
