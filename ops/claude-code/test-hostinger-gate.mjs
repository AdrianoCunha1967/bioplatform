// test-hostinger-gate.mjs - Rascunho IA para revisao humana (RT/dono do pacote).
// Testa hostinger-gate.mjs sem tocar em nada fora desta pasta: o teste copia o gate para um subdiretorio
// temporario (.test-run-<pid>) DENTRO da pasta do proprio teste, roda tudo la e remove o subdiretorio no final.
// O log e o arquivo de excecao de uso unico ficam ao lado da COPIA, nunca ao lado do gate instalado.
// Uso: node test-hostinger-gate.mjs   (Node 18+; sem dependencias). Sai com 1 se algum caso falhar.
import { spawnSync } from 'node:child_process';
import { copyFileSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const work = join(here, `.test-run-${process.pid}`);
const gate = join(work, 'hostinger-gate.mjs');
const ONCE = join(work, 'hostinger-gate.allow-once.json');
const LOG = join(work, 'hostinger-gate.log');

const READ = 'vps_virtual-machines_list';
const READ2 = 'vps_firewall_list';
const WRITE = 'vps_snapshots_create';
const WRITE2 = 'vps_virtual-machines_restart';

let failures = 0;
const check = (name, cond, detail = '') => {
  if (!cond) failures++;
  console.log(`${cond ? 'PASS' : 'FAIL'}  ${name}${cond || !detail ? '' : '  -> ' + detail}`);
};

const run = (tool_name, tool_input, rawInput) => {
  const r = spawnSync(process.execPath, [gate], {
    input: rawInput !== undefined ? rawInput : JSON.stringify({ tool_name, tool_input }),
    timeout: 10000,
    encoding: 'utf8',
  });
  return { status: r.status, stderr: r.stderr || '', error: r.error };
};
const exec = (operation) => run('mcp__hostinger__execute', { operation });
const multi = (ops) => run('mcp__hostinger__multi-execute', { steps: ops.map((operation) => ({ operation })) });
const readLog = () => (existsSync(LOG) ? readFileSync(LOG, 'utf8') : '');
const reset = () => { rmSync(ONCE, { force: true }); rmSync(LOG, { force: true }); };
const inFuture = (ms = 3600_000) => new Date(Date.now() + ms).toISOString();
const inPast = () => new Date(Date.now() - 3600_000).toISOString();
const writeOnce = (obj) => writeFileSync(ONCE, JSON.stringify(obj, null, 2));

try {
  mkdirSync(work, { recursive: true });
  copyFileSync(join(here, 'hostinger-gate.mjs'), gate);

  // (1) leitura -> 0
  reset();
  let r = exec(READ);
  check('1  leitura (__execute) passa', r.status === 0, `status=${r.status} ${r.stderr}`);

  // (2) escrita sem excecao -> 2 e log BLOQUEADO
  reset();
  r = exec(WRITE);
  check('2a escrita sem excecao e bloqueada (exit 2)', r.status === 2, `status=${r.status}`);
  check('2b log registra BLOQUEADO com a operacao', readLog().includes('BLOQUEADO: ' + WRITE), readLog());

  // (3) excecao de uso unico: 1o uso 0 (arquivo some, log EXCECAO usada), 2o uso 2
  reset();
  writeOnce({ operations: [WRITE], expires: inFuture(), reason: 'A-00 aprovacao registrada no chat (exemplo)' });
  r = exec(WRITE);
  check('3a excecao: primeiro uso passa (exit 0)', r.status === 0, `status=${r.status} ${r.stderr}`);
  check('3b excecao: arquivo removido apos o uso', !existsSync(ONCE));
  check('3c excecao: log tem "EXCECAO usada" e o motivo', /EXCECAO usada: vps_snapshots_create \| motivo: A-00 aprovacao registrada/.test(readLog()), readLog());
  r = exec(WRITE);
  check('3d excecao: segundo uso e bloqueado (exit 2)', r.status === 2, `status=${r.status}`);

  // (3e) usos contados por repeticao: 2 usos, o terceiro e bloqueado
  reset();
  writeOnce({ operations: [WRITE, WRITE], expires: inFuture(), reason: 'A-00 dois usos' });
  const s1 = exec(WRITE).status;
  const left = existsSync(ONCE) ? JSON.parse(readFileSync(ONCE, 'utf8')).operations : null;
  const s2 = exec(WRITE).status;
  const s3 = exec(WRITE).status;
  check('3e repeticao conta usos (0, 0, 2) e o arquivo sobra com 1 item apos o 1o uso',
    s1 === 0 && s2 === 0 && s3 === 2 && Array.isArray(left) && left.length === 1 && !existsSync(ONCE),
    `status=${s1},${s2},${s3} restante=${JSON.stringify(left)}`);

  // (4) excecao expirada -> 2, arquivo apagado, log "EXCECAO expirada e removida"
  reset();
  writeOnce({ operations: [WRITE], expires: inPast(), reason: 'A-00 expirada' });
  r = exec(WRITE);
  check('4a excecao expirada: bloqueia (exit 2)', r.status === 2, `status=${r.status}`);
  check('4b excecao expirada: arquivo apagado', !existsSync(ONCE));
  check('4c excecao expirada: log tem "EXCECAO expirada e removida"', readLog().includes('EXCECAO expirada e removida'), readLog());

  // (5) outra operacao, nao listada na excecao valida -> 2 e JSON identico byte a byte
  reset();
  writeOnce({ operations: [WRITE], expires: inFuture(), reason: 'A-00 so para snapshot' });
  const before = readFileSync(ONCE);
  r = exec(WRITE2);
  const after = existsSync(ONCE) ? readFileSync(ONCE) : null;
  check('5a operacao nao listada: bloqueia (exit 2)', r.status === 2, `status=${r.status}`);
  check('5b operacao nao listada: JSON da excecao identico byte a byte', after !== null && Buffer.compare(before, after) === 0);
  check('5c operacao nao listada: log tem BLOQUEADO e nao tem "EXCECAO usada"', readLog().includes('BLOQUEADO: ' + WRITE2) && !readLog().includes('EXCECAO usada'), readLog());

  // multi-execute
  reset();
  r = multi([READ, READ2]);
  check('6a multi-execute com duas leituras passa', r.status === 0, `status=${r.status} ${r.stderr}`);
  r = multi([READ, WRITE]);
  check('6b multi-execute com leitura + escrita e bloqueado', r.status === 2, `status=${r.status}`);
  r = run('mcp__hostinger__multi-execute', { steps: [] });
  check('6c multi-execute com steps vazio e bloqueado', r.status === 2, `status=${r.status}`);
  r = run('mcp__hostinger__multi-execute', {});
  check('6d multi-execute sem steps e bloqueado', r.status === 2, `status=${r.status}`);

  // excecao em multi-execute: cobre so a escrita, a leitura continua passando; consome 1 uso
  reset();
  writeOnce({ operations: [WRITE], expires: inFuture(), reason: 'A-00 multi' });
  r = multi([READ, WRITE]);
  check('6e multi-execute leitura + escrita coberta pela excecao passa e consome o uso', r.status === 0 && !existsSync(ONCE), `status=${r.status}`);

  // outros nomes de ferramenta e entrada invalida
  reset();
  r = run('mcp__x__search', { query: 'qualquer' });
  check('7a ferramenta de nome diferente (mcp__x__search) passa', r.status === 0, `status=${r.status}`);
  r = run('mcp__x__execute_extra', { operation: WRITE });
  check('7b nome que nao termina em __execute passa (limite documentado)', r.status === 0, `status=${r.status}`);
  r = run(null, null, 'isto nao e json');
  check('7c entrada que nao e JSON e bloqueada', r.status === 2, `status=${r.status}`);
  r = run('mcp__hostinger__execute', {});
  check('7d __execute sem operation e bloqueado', r.status === 2, `status=${r.status}`);

  // excecao ilegivel: nao libera e registra
  reset();
  writeFileSync(ONCE, '{nao e json');
  r = exec(WRITE);
  check('8  excecao ilegivel: bloqueia e registra "EXCECAO ilegivel"', r.status === 2 && readLog().includes('EXCECAO ilegivel'), `status=${r.status} ${readLog()}`);

  // (9) teto de validade: expires mais de 2 h a frente e recusado; arquivo intacto (evidencia), sem "EXCECAO usada"
  const refused = (label, obj, needle) => {
    reset();
    writeOnce(obj);
    const before9 = readFileSync(ONCE);
    const rr = exec(WRITE);
    const after9 = existsSync(ONCE) ? readFileSync(ONCE) : null;
    const lg = readLog();
    check(label + ': bloqueia (exit 2)', rr.status === 2, `status=${rr.status}`);
    check(label + ': JSON intacto byte a byte', after9 !== null && Buffer.compare(before9, after9) === 0);
    check(label + ': log tem "' + needle + '" e nao tem "EXCECAO usada"', lg.includes(needle) && !lg.includes('EXCECAO usada'), lg);
  };
  refused('9a expires em agora + 3 h', { operations: [WRITE], expires: inFuture(3 * 3600_000), reason: 'A-00 teto' }, 'EXCECAO recusada: expires acima do teto');
  refused('9b expires em 2099', { operations: [WRITE], expires: '2099-01-01T00:00:00Z', reason: 'A-00 teto' }, 'EXCECAO recusada: expires acima do teto');
  reset();
  writeOnce({ operations: [WRITE], expires: inFuture(115 * 60_000), reason: 'A-00 dentro do teto' });
  r = exec(WRITE);
  check('9c expires em agora + 1 h 55 min passa (dentro do teto)', r.status === 0 && !existsSync(ONCE), `status=${r.status} ${readLog()}`);

  // (10) reason precisa COMECAR com ID de aprovacao /^(A|U|T)-\d+/
  refused('10a reason sem ID', { operations: [WRITE], expires: inFuture(), reason: 'aprovado no chat' }, 'EXCECAO recusada: reason sem ID');
  refused('10b reason com ID fora do inicio', { operations: [WRITE], expires: inFuture(), reason: 'aprovacao A-03' }, 'EXCECAO recusada: reason sem ID');
  refused('10c reason "A-" sem numero', { operations: [WRITE], expires: inFuture(), reason: 'A- sem numero' }, 'EXCECAO recusada: reason sem ID');
  refused('10d reason ausente', { operations: [WRITE], expires: inFuture() }, 'EXCECAO recusada: reason sem ID');
  refused('10e reason com prefixo fora do padrao (X-)', { operations: [WRITE], expires: inFuture(), reason: 'X-12 outro prefixo' }, 'EXCECAO recusada: reason sem ID');
  for (const id of ['U-7', 'T-3']) {
    reset();
    writeOnce({ operations: [WRITE], expires: inFuture(), reason: id + ' aprovado (exemplo)' });
    r = exec(WRITE);
    check(`10f reason iniciada por ${id} passa`, r.status === 0 && !existsSync(ONCE), `status=${r.status} ${readLog()}`);
  }
} catch (e) {
  failures++;
  console.log('FAIL  erro inesperado no teste: ' + (e && e.stack || e));
} finally {
  rmSync(work, { recursive: true, force: true });
}

console.log(failures === 0 ? '\nTodos os casos passaram.' : `\n${failures} verificacao(oes) falharam.`);
process.exit(failures === 0 ? 0 : 1);
