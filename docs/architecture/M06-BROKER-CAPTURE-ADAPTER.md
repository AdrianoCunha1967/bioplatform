# Candidato broker–M06 — adapter privado de captura

Estado: **candidato offline isolado**. O módulo não está ligado ao broker, ao runtime do Paperclip, a uma conta Drive real, ao PostgreSQL ativo ou a um armazenamento escolhido. Nenhuma captura real foi feita.

## Identificação do candidato para revisão

- Branch: `c1/m06-broker-adapter-20261101`
- Worktree: `/home/aiops/workspace/bioplatform-c1-m06-broker-adapter-20261101`
- Base histórica: `ed926844eadd4d5938783f0a37bd4eda0db39f3b`; código e CI publicados no commit assinado `3816c97771e007c8e5b5f7207783027e4afa5be8` do PR #12.
- O checkpoint inicial sem commit foi superado pela publicação privada do PR #12. Integração em `main` e adoção em runtime continuam etapas distintas, com responsáveis e requisitos próprios.
- `docs/architecture/M06-CANDIDATE-MANIFEST-20261102.json` preserva os hashes do checkpoint anterior à publicação; os arquivos estão versionados. Conferir o commit exato e os recibos posteriores de execução/CI, sem tratar afirmações históricas de Actions pendente como estado atual.
- Documento deste candidato: `docs/architecture/M06-BROKER-CAPTURE-ADAPTER.md`.

## Base e dependências integradas

O candidato parte de `ed926844eadd4d5938783f0a37bd4eda0db39f3b` (merge PR11). A ancestralidade dessa base inclui o ledger de tentativas (`3755be941b91cfb74d52c6f7be289525f3183214`), o streaming M06 (`e5c864d0ea29b715bce725d6befa138e5252d7c0`) e o transporte regional RAB (`1ec2dc13df9bccc6bc972de3dd62141c712cffe5`). Assim, o adapter consome contratos que já estão na base e não altera os arquivos pertencentes a essas frentes.

Essa cadeia comprova apenas disponibilidade do código-base. Não comprova provider de autoridade, identidade/IAM real, sink privado durável, configuração de runtime nem operação de produção.

## Fluxo planejado

```mermaid
sequenceDiagram
    autonumber
    participant B as Broker interno
    participant A as Adapter broker–M06
    participant N as Autoridade nativa
    participant I as Identidade regional autorizada
    participant D as DriveDocuments M06
    participant R as Transporte regional autorizado
    participant L as Ledger PostgreSQL
    participant S as Sink privado

    B->>A: intent_id + source_id + attempt_id
    A->>N: ler decisão autorizada e binding
    N-->>A: autorização verificada + versão/fonte/região
    A->>I: confirmar identidade/região vigentes
    I-->>A: identidade autorizada ou recusa
    A->>D: inspecionar metadata e ACL
    D->>R: metadata GET limitado
    R-->>D: revisão + ACL + capabilities
    D-->>A: inspeção sem conteúdo
    A->>N: revalidar decisão, identidade e escopo
    A->>L: reservar o mesmo attempt_id
    L-->>A: COMMIT confirmado e attempt ligado
    D->>A: factory após rechecagem de metadata/ACL, antes da mídia
    A->>N: revalidar autoridade, expiração, fonte e região
    A->>L: conferir fence/head da mesma attempt
    A-->>D: criar stage somente se as validações continuarem atuais
    A->>D: capturar em streaming para stage privado
    D->>R: stream limitado, regional e sem redirecionamento
    R-->>S: chunks para stage temporário privado
    D->>A: callback de validação imediatamente antes do commit
    A->>N: revalidar autorização, fonte e região
    N-->>A: decisão vigente ou recusa
    A->>I: revalidar identidade/região
    I-->>A: identidade vigente ou recusa
    A->>L: conferir estado, cabeça e versão do mesmo attempt
    L-->>A: binding corrente ou drift
    A-->>D: permitir commit ou limpar o stage
    D->>S: commit idempotente pela chave do attempt
    S-->>D: publicação imutável ou resultado desconhecido
    A->>L: recibo positivo ou outcome_unknown no mesmo attempt
    A-->>B: somente metadata/referência opaca
```

## Limites de segurança

- O broker fornece apenas IDs estáveis. Identidade, autorização, transporte, política regional, ledger e sink são dependências do runtime confiável.
- `CaptureAuthorization` valida no construtor UUID, operação, versões, digests, IDs, rótulos e prazo UTC em formato canônico. Uma resposta malformada do provider autorizado falha fechada antes de acessar ledger, metadata ou mídia.
- A factory de sink do M06 é chamada após sua rechecagem de metadata/ACL e imediatamente antes do primeiro GET de mídia. Nesse ponto o adapter revalida autoridade nativa, expiração, vínculo regional e fence da attempt; se falhar, nem cria stage nem inicia o download. O mesmo guard é repetido dentro de `sink.commit`.
- Uma instância do adapter serializa captura e reconciliação; a reserva concorrente entre processos continua protegida pelo CAS/lock do ledger. A finalização e a reconciliação conferem a cabeça/versão corrente e o estado da mesma attempt, além das versões imutáveis `authorized_version` e `dispatch_version`.
- A fábrica offline `create_regional_drive_consumer` resolve credenciais somente por `RegionalIdentitySource`, confere identidade/região/autorização, constrói `RegionalPolicy` obrigatória e a passa a `create_isolated_transport`. Não há ramo com `None` nem fallback genérico. O contrato exige `transport_matches_region(authorization, identity, transport)` na construção e volta a conferi-lo antes da captura, no commit e na reconciliação. Isso obriga o futuro provider a vincular as credenciais ao transporte exato e provar que a localização RAB vigente cobre a região autorizada; o RAB valida `allowedLocations`, mas não recebe a região de negócio por si só. A implementação/qualificação desse provider segue pendente. O construtor não usa credenciais reais e não está ligado a runtime de produção.
- A API IAM `getAllowedLocations` retorna `locations[]` legível e `encodedLocations` hexadecimal ([referência oficial](https://cloud.google.com/iam/docs/reference/credentials/rest/v1/projects.serviceAccounts/getAllowedLocations)). Na versão fixada `google-auth 2.62.0`, o snapshot local `_RegionalAccessBoundaryData` contém somente `encoded_locations`, `expiry`, `cooldown_expiry` e `cooldown_duration`; `process_regional_access_boundary_info` guarda apenas `encodedLocations`. Portanto o provider não pode inferir a região decodificando um bitmask por conta própria: precisa obter a resposta IAM completa por leitura qualificada e comprovar que ela corresponde ao mesmo `encoded_locations` vigente do transporte exato, ou falhar fechado.
- O runtime regional devolve `close()` para o dono do consumidor encerrar explicitamente o transporte e suas sessões no shutdown.
- Falha ao fechar o transporte durante a construção regional é retornada como limpeza não confirmada, sem expor detalhe do provider.
- A reserva do ledger ocorre antes de iniciar o stream de mídia. Leitura de ledger não concede permissão para repetir a captura.
- O `commit` do sink revalida decisão, expiração, região e binding/cabeça/versão do attempt; se a validação prévia falhar, ele próprio limpa o stage. Se a limpeza falhar, o adapter sinaliza revisão operacional e não apresenta sucesso. Depois de entrar no backend, qualquer exceção vira resultado desconhecido.
- O recibo `confirmed` exige evidência positiva do sink, ligada ao mesmo attempt, source, revisão, hash e tamanho. Sem readback confiável, manter pendente/desconhecido e pedir reconciliação manual.
- A forma autoritativa do snapshot do ledger é `effect`, `head`, `attempt` e `receipts`. O vínculo com a cabeça ativa vem de `head.active_attempt_id`/`head.effect_version`; o objeto da tentativa não contém `active_attempt_id`. A reserva validada exige os dois registros e a verificação pré-commit repete esse fence antes da publicação.
- A reconciliação de um efeito já confirmado valida o formato persistido de `execution_receipts`: além dos refs, verifica schema, UUID do recibo, tenant, intent, versão, `procedure_version` e os timestamps `occurred_at`/`recorded_at`. A validação corresponde às colunas das migrações 001/002; não usa um formato abreviado que o snapshot PostgreSQL não retorna.
- Reconciliação primeiro confere que o `source_id` recebido corresponde à autorização e verifica no ledger se já há recibo positivo do mesmo attempt, cobrindo COMMIT PostgreSQL confirmado sem resposta. Para tentativas ainda `dispatched`/`outcome_unknown`, exige autorização dentro do prazo, valida estado, cabeça e versões do ledger antes de ler metadata/ACL pela M06 e consulta apenas a chave durável do sink. Não baixa mídia do Drive, não cria outro attempt e não reenvia.
- MCP permanece limitado a metadata e referência opaca. Conteúdo, bytes e Base64 não são retornados.
- Não se afirma atomicidade entre Drive, storage e PostgreSQL, nem exactly-once externo.

## Portas ainda abertas

1. Configurar `PostgresAttemptLedger` com uma fábrica de conexão qualificada e implementar/qualificar o provider de autoridade nativa. O provider deve validar o binding nativo (incluindo o `payload_sha256`) e provar que o payload/hash do efeito vincula `source_id`, revisão, identidade e região; também deve demonstrar que a região efetiva autorizada corresponde à localização permitida vigente do RAB, antes da captura e novamente antes do commit. Provar principal, tenant, permissões, versão, expiração e revogação no consumidor real. `approval_binding_matches` é somente uma checagem necessária de integridade, não prova de autorização. O ledger comum não tem colunas próprias para fonte/região, então o adapter offline não declara esse vínculo como qualificado.
2. Ligar um `RegionalIdentitySource` real, autenticado pelo consumidor, e qualificar IAM/região, revogação e restauração de credenciais; hoje só o contrato/factory está preparado.
3. Selecionar storage privado com stage isolado, idempotência durável por `attempt_id`, imutabilidade de versão, limpeza pré-commit e readback positivo do mesmo objeto.
4. O adapter restringe referências do sink a identificadores opacos sem esquema de URL, query string, espaços/cabeçalhos ou formato JWT; aceita rótulo de implementação restrito e exige coleção, vínculo e esquema fechados para recibos lidos. A qualificação do provider ainda precisa confirmar que os recibos nunca transportam conteúdo, credenciais, URL de autorização ou cabeçalhos.
5. A suíte sintética preparada cobre chamada da factory com `RegionalPolicy`, atestação RAB da região vinculada ao transporte exato e drift regional antes do commit, fechamento explícito do runtime regional, mismatch de identidade/região antes da factory de transporte, falha sanitizada ao fechar transporte na construção, rejeição de URLs/queries/cabeçalhos/referências JWT e rótulos URL-like, esquema e coleção fechados de recibos, mapeamento de `claim`/recibo PostgreSQL, confirmação via recibo PostgreSQL após ACK incerto, recusa de fonte divergente e drift de estado/cabeça/versão do attempt durante reconciliação/finalização, expiração bloqueando readback de tentativa desconhecida, falha da limpeza pré-commit, reserva antes do commit, recusa de transporte não qualificado, concorrência na instância, revogação/expiração antes da publicação, resultado desconhecido e readback same-key sem novo GET de mídia. Foram acrescentados casos de inconsistência no `head` retornado pela reserva e no fence imediatamente antes do commit. No checkpoint inicial esses métodos ainda não haviam sido executados. A execução posterior de 41/41 e a liberação específica estão registradas abaixo; uma nova execução ainda exige janela própria.
6. A revisão independente inicial foi concluída na M3 com três findings importantes e dois menores. As correções locais e sete regressões estão em `M06-REVIEW-FIXES-20261102.md`; receberam revisão estática favorável R1/R2 e execução posterior de 41/41 métodos, descritas abaixo. Publicação e CI constam no PR #12; integração e gates de runtime continuam próprios.

## Matriz de aceite do adapter broker–M06

| Requisito do handoff | Evidência no candidato | Estado para aceite |
|---|---|---|
| Factory regional obrigatória, ligada à identidade autorizada e região efetiva | `create_regional_drive_consumer` exige `RegionalPolicy` e verifica identidade/região; o runtime expõe `close()`; não há fallback genérico | Transporte regional estruturado offline; vínculo do provider entre região autorizada e `allowedLocations` efetivo pendente |
| MCP metadata-only, sem conteúdo/Base64 | A API do adapter devolve apenas o `DocumentCapture` metadata; nenhuma rota MCP foi conectada | Limite local definido; wiring MCP/runtime pendente |
| Fonte, versão, autorização, região, attempt e efeito vinculados | Revalidação M06 + bindings e fences do ledger; provider nativo precisa demonstrar o vínculo do payload/hash com fonte e região | Parcial; provider nativo real pendente |
| Reserva antes de publicar; sem resend em outcome desconhecido; readback do mesmo attempt | `capture` reserva antes do stream e `reconcile` consulta só a mesma chave | Implementado no seam offline; sem sink real qualificado |
| Sink privado, stage, idempotência, imutabilidade e readback durável | Guard de commit e contrato `DurableCaptureSink`; nenhum backend concreto escolhido | Contrato preparado; implementação/qualificação pendente |
| Erros e recibos sanitizados; sem alegações de atomicidade/exactly-once | Erros públicos são fixos; referências/recibos têm schema lexical fechado; limitações registradas | Parcial até qualificar provider e armazenamento |
| Casos sintéticos discriminantes | 41 métodos em `tests/document_access/test_broker_capture_adapter.py`, executados em 02/11/2026 às 21:25 UTC | 41 aprovados, zero falhas/erros/skip/xfail; ambientes existentes, rede bloqueada e janela exclusiva documentada |
| Revisão independente e transferência ao coordenador | Revisões R1/R2 favoráveis no escopo estático; suíte R2 aprovada | Preparado para PR privado assinado; publicação verificável pelo histórico Git/PR. Integração no runtime e deploy permanecem pendentes |

## Estado da trava

Na checagem inicial de 2026-11-02, `/home/aiops/scratch/bioplatform-master-execution-20261031/HEAVY-VPS.lock` existia vazio, com modo `0600`, sem registro de liberação. O arquivo vazio não foi tratado como prova de liberação. Posteriormente o coordenador liberou tentativas específicas; cada execução adquiriu `flock` exclusivo não bloqueante, preservou o inode e liberou a trava ao terminar. As tentativas anteriores e suas falhas foram retidas.

O recibo atual está em `/home/aiops/workspace/bioplatform-m3-execucao-20261102/evidence/M06-R2-SUITE-20261102.json`, attempt `e8f3fd7c-328e-4d58-84e8-2e20b1b1c88e`, exit 0. A telemetria registra uma sondagem local `bind(::1,0)` de `urllib3._has_ipv6` na pré-importação, bloqueada, e zero demais tentativas nas chamadas comuns interceptadas. Não restou processo do mesmo usuário no grupo da suíte. A guarda cobre os pontos comuns do CI, sem constituir sandbox universal. Nenhum DB, serviço, credencial real ou provider foi qualificado por esses testes; a aprovação do seam offline não fecha os gates de runtime acima.

## Qualificação do ambiente de CI

O job padrão foi ajustado para preparar um venv temporário e instalar `tests/document_access/requirements-broker.lock`, que reaproveita os pins/hashes RAB e acrescenta o driver de teste Psycopg binary, evitando dependência de `libpq` não comprovada no runner. O interpretador do mesmo venv executa a descoberta integral com `-I -B`; o módulo do broker é obrigatório. A revisão independente do CI foi favorável. Em 02/11 às 21:45 UTC, os blocos exatos de setup e teste do workflow foram executados na VPS em ambiente limpo: instalação concluída e 310/310 testes aprovados. O recibo é `CI-EXECUTABLE-QUALIFICATION-20261102.json` na área de execução M3. Isso qualifica esses passos locais; o resultado nativo de GitHub Actions deve ser consultado no PR e no head correspondente. Não foram alterados triggers, permissões ou o job regional.
