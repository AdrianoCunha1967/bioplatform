# Revisão estática local do candidato M06 — 2026-11-02

Registro histórico da auto-revisão anterior às janelas de execução. O estado atual está no manifesto e no quadro de aceite de `M06-BROKER-CAPTURE-ADAPTER.md`; as referências abaixo a testes não executados descrevem aquela etapa.

Status: **o contrato offline exige atestação explícita de região do transporte e valida a forma real do snapshot do ledger; o aceite do adapter broker–M06 continua aberto**. Esta é uma auto-revisão estática do candidato offline, não a revisão independente exigida pelo handoff e não qualifica provider, identidade, sink ou runtime reais. O identificador C1-14 foi omitido aqui porque o handoff do adapter colide com o C1-14 já usado no ledger para outra correção.

## Escopo observado

- Base `ed926844eadd4d5938783f0a37bd4eda0db39f3b`; branch `c1/m06-broker-adapter-20261101`.
- O proprietário desta conversa orientou esta sessão a assumir pendências sem sobrepor as frentes ativas. Esta atribuição identifica o writer deste checkout; não substitui o aceite posterior do coordenador exigido para integração.
- Leitura e ajuste de `integrations/drive/broker_capture.py`, da API congelada `DriveDocuments.capture_to_sink`, do transporte RAB e dos casos sintéticos preparados.
- Nenhum teste foi executado; nenhum serviço, banco, credencial, Drive real, runtime Paperclip ou arquivo da VPS foi alterado.

## Gate de provider: região autorizada versus região efetiva do transporte

O adapter compara `authorization.region` com a região devolvida por `RegionalIdentitySource.is_current`. A `RegionalPolicy` passada ao transporte prende o service account por e-mail. O transporte regional valida o `allowedLocations` corrente e o header correspondente, mas essa API não recebe a região esperada pela autorização. Para fechar a lacuna de composição, o candidato agora exige `transport_matches_region(authorization, identity, transport)` e repete essa atestação nos guardas do commit e da reconciliação.

O contrato local agora falha fechado se o provider não oferecer essa atestação. A composição ainda não prova a semântica dela até existir um provider real qualificado: manter o aceite do adapter broker–M06 pendente até esse provider vincular as credenciais ao transporte exato e demonstrar, com teste discriminante, que a região decodificada/normalizada do `allowedLocations` vigente cobre `authorization.region` imediatamente antes da publicação. Recusar mismatch, dado ausente, obsoleto ou ambíguo. Não alterar o contrato RAB pertencente a outra frente neste candidato.

A referência oficial IAM documenta que `getAllowedLocations` retorna `locations[]` e `encodedLocations`. O ambiente de teste isolado já contém exatamente `google-auth 2.62.0`; inspeção somente de fonte confirmou que seu snapshot privado conserva o bitmask/expiração e descarta a lista legível. A fonte e a versão estão registradas em `M06-BROKER-CAPTURE-ADAPTER.md`. O provider futuro deve obter a resposta completa sem presumir um decoder do bitmask e vinculá-la ao mesmo estado RAB do transporte.

Esse gate é de qualificação do provider e não uma alegação de que o código atual executou uma captura fora da região. Nenhuma região real foi observada nesta revisão.

## Verificações estáticas

- A inspeção do `integrations/common/attempt_ledger.py` encontrou a forma do snapshot: o vínculo da cabeça ativa é `head.active_attempt_id`, não um campo da tentativa. O adapter agora exige esse `head` na reserva, confere o `effect_version` correspondente e usa o mesmo fence pré-commit; também verifica explicitamente o estado `dispatched` do efeito.
- A comparação das migrações 001/002 com `_read()` revelou que recibos persistidos incluem `schema`, UUID `receipt_id`, `tenant_id`, `intent_id`, `intent_version`, `procedure_version` e `recorded_at`, além dos campos de evidência. O adapter agora exige essas chaves e confere o binding de tenant/intent/versão/procedimento e timestamps UTC; o fixture sintético foi ajustado ao formato efetivamente serializado pelo PostgreSQL.
- A ordem da API M06 (`_verify_snapshot` → `sink_factory` → stream) permite uma última checagem nativa e do fence antes do GET de mídia. O adapter agora executa nesse ponto autorização/revogação, expiração, vínculo regional e estado da attempt; falha antes de criar stage. A checagem equivalente no commit permanece como segunda barreira.
- `CaptureAuthorization.__post_init__` agora valida UUID/tenant/operação, intent version sem `bool`, hash, source ID/revisão, textos vinculados e prazo UTC. Isso rejeita valores de provider malformados no limite da construção, antes de chamadas ao ledger ou ao Drive.
- Foram acrescentados cinco casos sintéticos ao conjunto original: bindings nativos não canônicos rejeitados na construção; rejeição de `head` divergente imediatamente após reserva; drift de `head` no callback pré-commit, que deve limpar o stage sem publicar; revogação nativa após reserva antes da criação do stage/mídia; e drift de revisão/ACL durante o streaming pela composição adapter→M06, que deve abortar o stage privado sem sucesso. O total preparado nessa auto-revisão foi 34 métodos; a suíte permaneceu sem execução enquanto não houver liberação registrada da trava de carga.
- `python3 -m py_compile integrations/drive/broker_capture.py tests/document_access/test_broker_capture_adapter.py` concluiu sem erro. `git diff --check` concluiu sem erro. Nenhuma suíte foi executada.
- Conclusão restrita: a validação estática do binding de ledger corresponde agora ao shape lido no snapshot, mas apenas execução sintética autorizada pode confirmar o comportamento. Nenhum teste executado, review independente ou gate de produção pode ser inferido desta leitura.

## Atualização M3 após revisão independente

A revisão independente em `/home/aiops/workspace/bioplatform-m3-execucao-20261102/evidence/INDEPENDENT-M06-REVIEW.md` encontrou três defects do seam e dois pontos menores. A resposta está em `M06-REVIEW-FIXES-20261102.md`. A candidata atual tem 41 métodos preparados (sete regressões novas); as correções aguardam reavaliação e a suíte segue não executada. A primeira revisão não aprova automaticamente os novos hashes.

## Atualização após a janela de 21:25 UTC

R1 e R2 independentes foram favoráveis no escopo estático. A suíte R2 executou os 41 métodos com exit 0, sem falhas, erros, skip ou xfail. A produção manteve o hash da R1; após a falha executável do mock, somente o patch de `close` no teste recebeu `autospec=True`. A evidência vigente é `M06-R2-SUITE-20261102.json` na área de execução M3. Este acréscimo documental não altera o escopo histórico da auto-revisão nem comprova providers, storage, integração ou produção.
