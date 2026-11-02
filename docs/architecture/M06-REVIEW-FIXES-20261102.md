# Correções da revisão independente — M3-03-BROKER — 02/11/2026

Estado: alterações locais de source e casos preparados; execução da suíte não autorizada pela janela atual. A revisão inicial independente permanece imutável em `/home/aiops/workspace/bioplatform-m3-execucao-20261102/evidence/INDEPENDENT-M06-REVIEW.md`. Esta resposta não a substitui e não declara aceite de runtime.

## Resposta aos findings

- **I1 / prazo:** o guard de mídia/commit repete o relógio confiável após revalidação e leitura do fence, antes de autorizar a entrada no backend. A reconciliação revalida o prazo novamente depois de metadata/autoridade e da consulta ao método do provider, imediatamente antes do readback. São verificações sequenciais; não constituem transação atômica com revogação remota nem preempção de I/O bloqueado.
- **I2 / interrupção pré-backend:** `_GuardedSink.commit` protege a validação contra toda `BaseException`, limpa pelo próprio guard e relança a interrupção. M06 já marcou seu commit boundary e normaliza esse erro; o adapter distingue a ausência de entrada no backend e preserva a attempt para recuperação explícita. Falha da limpeza permanece sinalizada. A lógica depois da invocação do backend mantém resultado desconhecido, sem abort/retry.
- **I3 / stage recusado:** quando um stage foi retornado mas o guard não chegou a ser entregue, o adapter assume a limpeza no handler anterior ao backend. Método de evidência ausente e propriedade que lança são cobertos; abort ausente/falho exige revisão operacional por limpeza não confirmada.
- **M1 / teste:** a asserção que proibia a substring `content` foi substituída por verificação do esquema fechado de recibo e dos metadados de versão, permitindo o digest `content_sha256` obrigatório sem admitir conteúdo bruto.
- **M2 / hashes:** a arquitetura passa a apontar para o manifesto vigente, evitando outra cópia de hashes envelhecida.

## Sete regressões preparadas

1. Prazo atravessado na última leitura do fence antes do commit deve impedir publicação e limpar stage.
2. Prazo atravessado durante metadata na reconciliação deve impedir readback privado.
3. KeyboardInterrupt na revalidação do commit deve limpar bytes temporários sem invocar backend.
4. SystemExit nessa revalidação com falha do abort deve manter limpeza não confirmada.
5. Sink sem `commit_evidence` deve ser limpo antes de mídia.
6. Propriedade que lança durante validação do sink deve limpar stage e sanitizar erro.
7. Stage recusado sem abort executável deve sinalizar limpeza não confirmada.

Total preparado: **41 métodos**. Nenhum foi executado nesta correção. As verificações realizadas foram leitura direta/AST dos dois arquivos, contagem dos métodos e diagnóstico de whitespace nos arquivos não rastreados. `git diff --check` comum não cobre arquivos untracked e não é usado para provar a ausência de problemas nesses arquivos.

Os before-images foram reconstruídos por reversão das alterações e seus SHA-256 correspondem aos dois hashes da revisão inicial em `/home/aiops/workspace/bioplatform-m3-execucao-20261102/evidence/reviewed-before/`; o patch correspondente está em `../M06-CORRECTIONS.patch` nesse workspace. Isso permite revisar a mudança exata sem commit ou stage no índice Git.

Antes de integrar: reavaliar esta versão com revisor independente, obter liberação documentada da janela e executar os casos exigidos, corrigindo qualquer falha real. Providers de autoridade/região, sink durável, DB e consumidor real permanecem gates abertos. A candidata continua isolada, sem commit/push/PR/deploy e sem modificar ledger comum ou migrações.

## R2 — findings da primeira validação executável

A tentativa inicial terminou com dependências ausentes no Python de sistema. A segunda usou o interpretador RAB e o site-packages psycopg existentes, sem instalação, cópia, DB, credenciais ou serviços. Rodou os41 métodos:40 passaram; uma asserção de mock falhou. O patch de classe sem autospec não vincula self, embora a asserção esperasse a instância. Ajustado somente esse patch para autospec=True, preservando a exigência de fechamento da instância exata. Source de produção continua com o hash da R1.

O runner externo também classificou como tentativa de rede a sondagem local de IPv6 de urllib3 durante importação. O bind foi bloqueado. Na revisão do runner, dependências são importadas sob o mesmo bloqueio antes da fase de testes; só a sondagem exata bind(::1,0), originada em urllib3.util.connection._has_ipv6 nessa fase, é classificada separadamente. Todas as chamadas continuam negadas; qualquer outra tentativa em qualquer fase faz falhar a qualificação. Logs/recibos das tentativas permanecem em /home/aiops/workspace/bioplatform-m3-execucao-20261102/evidence/M06-SYNTHETIC-SUITE-20261102.* e M06-QUALIFIED-SUITE-20261102.*. Nova execução ainda depende da revisão e liberação documentadas para esta versão.

## Resultado R2 — 02/11/2026, 21:25 UTC

A revisão independente R2 aprovou estaticamente o ajuste do mock e a discriminação do runner. A origem IPv6 da chamada única na tentativa anterior era uma inferência compatível com a fonte, pois a telemetria antiga não a individualizava. Na nova tentativa, autorizada e sob flock exclusivo, a telemetria registrou explicitamente o probe local de urllib3 durante a pré-importação, mantendo-o bloqueado, e zero demais tentativas. Os 41 métodos passaram com zero falhas, erros, skip e xfail. Trava liberada; processo coletado; grupo da suíte sem remanescentes visíveis do mesmo usuário.

Recibo: /home/aiops/workspace/bioplatform-m3-execucao-20261102/evidence/M06-R2-SUITE-20261102.json. Os sources de produção e teste mantiveram seus hashes antes/depois da execução. As atualizações documentais posteriores apenas registram esses resultados; aceite de integração e gates reais permanecem abertos. Nenhum teste de provider, DB, storage durável ou runtime foi realizado.
