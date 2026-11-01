# Experimental regional-boundary transport

Research-only candidate; this directory is not wired to the broker, Paperclip, n8n, or any production runtime. The default RAB interlock remains closed absent an explicit RegionalPolicy. Do not use real credentials or provider endpoints here.

Tests require the versions identified in LEIA-RAB-ADAPTER.md and execute explicitly from this directory with a separately provisioned, hash-verified offline environment. The regional-access CI job installs hash-pinned dependencies and exercises these synthetic tests. Synthetic tests do not qualify provider policy, authorization, identity, egress, signer custody, deadlines, telemetry, thread lifecycle, concurrent state, or external effects. There is no production enablement through this artifact.

The two test modules were adapted to resolve the repository from this directory, and the SyntheticCredentials fixture was extracted from the prior compatibility test to avoid importing a live broker connector. The underlying adapter was copied without modification.

Reproducibility: `requirements.lock` contains the exact hash-locked dependency set used for the synthetic tests. Provision an isolated environment only from a separately verified local wheelhouse using `pip install --no-index --find-links <wheelhouse> --require-hashes -r experiments/rab/requirements.lock`. Run `python -I -B experiments/rab/run_ci.py` in that environment; these are synthetic checks, not production health checks. The socket guards cover common Python calls, not subprocess network isolation.

This v2 intentionally removes automatic retry and automatic Drive 401 refresh/replay; see RETRY-POLICY.md. This diverges from the historical handoff.

The C1 candidate also rechecks the monotonic regional-wait deadline after polling: a delayed wakeup must not admit Drive when the boundary first becomes ready at or after that deadline. This is a local admission check, not a global HTTP/authentication/body-read deadline or cancellation guarantee. Context7 source: [CPython time documentation](https://github.com/python/cpython/blob/main/Doc/library/time.rst), which documents that sleep can overshoot and monotonic time is independent of wall-clock changes. The index is `main`; the unchanged clock semantics are exercised here on the pinned Python 3.12.3 environment, without assuming newer APIs.

The CI runner may download hash-verified wheels from PyPI; package hashes do not independently establish publisher identity. The socket guards apply inside the Python test process and do not isolate subprocesses. The hosted runner consumes Actions minutes and carries no production secrets or deploy authority.

## Explicit regional streaming candidate (C1, offline)

`AuthorizedDriveTransport.stream_to(path, *, params, max_bytes, write)` now implements
M06's explicit streaming interface. It returns `None`; it never commits a sink.
`get` retains its materialized bytes API. Both enter the same serialized admission,
identity/authentication/lookup and fixed-origin HTTP path. Regional callers retain
native readonly credentials, the post-wait regional deadline, required matching
`x-allowed-locations`, no redirects, identity encoding, zero retries and zero
401 refresh/replay. This is an offline candidate, not runtime/provider qualification.

The common raw reader requests at most 64 KiB, checks byte type and actual length,
rejects an extra byte beyond the aggregate limit before writing it, and requires
an exact integer write count (including rejecting bool/None/short writes). Only
`get` collects and joins body chunks. Stream keeps one bounded body chunk at a time;
a trusted writer must independently implement private staging, quotas, commit and
reconciliation as described in `docs/architecture/DOCUMENT-STREAM-CAPTURE.md`.
That document's earlier statement that this experimental transport is get-only
records the PR9 baseline; this candidate adds the explicit regional path.

Session/credential/auth-request/policy/lookup identities and session guards are
revalidated before/after reads, after writer callbacks and at EOF. Regional data
and an immutable copy of the originally sent regional header must still agree;
changing both the cached boundary and mutable prepared-request headers is rejected. A reentrant get/stream/close is
rejected; other threads retain the existing lock serialization. Callback mutation
can cause rejection after a prefix entered a private sink, which must abort it.
Checks are sequential, not atomic with the provider, sink or concurrent mutation.
Original lookup state/policy are retained for worker shutdown even if callback
references change. Socket timeouts and lookup admission waits are unchanged; no
whole-operation deadline or preemptive cancellation is added. Interruptions close
the response; cleanup failures remain visible to the transport lifecycle.

`test_rab_stream.py` uses a synthetic native signer and the real pinned google-auth
flow. It covers auth/lookup ordering, IAM denial, missing/stale regional state,
401/redirect/encoding rejection without body/writer calls, writer and reader
failure/interruption, exact count/size/chunk bounds, reentrancy/concurrency/close,
callback mutation, delayed regional-wait wakeups, lookup worker cleanup, generated
8 MiB bounded-memory streaming and the real M06 capture/revalidation path with a
private temporary-file transaction. No provider/network or real secret is used.
The offline tests do not close C1-13/C1-14 or production provider/storage gates.

Context7 was primary: resolved Requests to `/psf/requests` and queried raw streaming
and closure. Returned maintainer sources were
[advanced usage](https://github.com/psf/requests/blob/main/docs/user/advanced.rst)
and [quickstart](https://github.com/psf/requests/blob/main/docs/user/quickstart.rst).
The index is `main`, not a version-matched release. Local inspection of pinned
Requests 2.34.2 confirmed `HTTPAdapter.send` sets `decode_content=False`; urllib3
2.8.0 provides bounded `HTTPResponse.read(amt, decode_content, cache_content)`.
The synthetic tests exercise the used interfaces on Python 3.12.3 / google-auth
2.62.0. No dependency was installed or changed.
