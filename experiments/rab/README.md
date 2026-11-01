# Experimental regional-boundary transport

Research-only candidate; this directory is not wired to the broker, Paperclip, n8n, or any production runtime. The default RAB interlock remains closed absent an explicit RegionalPolicy. Do not use real credentials or provider endpoints here.

Tests require the versions identified in LEIA-RAB-ADAPTER.md and execute explicitly from this directory with a separately provisioned, hash-verified offline environment. The regional-access CI job installs hash-pinned dependencies and exercises these synthetic tests. Synthetic tests do not qualify provider policy, authorization, identity, egress, signer custody, deadlines, telemetry, thread lifecycle, concurrent state, or external effects. There is no production enablement through this artifact.

The two test modules were adapted to resolve the repository from this directory, and the SyntheticCredentials fixture was extracted from the prior compatibility test to avoid importing a live broker connector. The underlying adapter was copied without modification.

Reproducibility: `requirements.lock` contains the exact hash-locked dependency set used for the synthetic tests. Provision an isolated environment only from a separately verified local wheelhouse using `pip install --no-index --find-links <wheelhouse> --require-hashes -r experiments/rab/requirements.lock`. Run `python -I -B experiments/rab/run_ci.py` in that environment; these are synthetic checks, not production health checks. The socket guards cover common Python calls, not subprocess network isolation.

This v2 intentionally removes automatic retry and automatic Drive 401 refresh/replay; see RETRY-POLICY.md. This diverges from the historical handoff.

The CI runner may download hash-verified wheels from PyPI; package hashes do not independently establish publisher identity. The socket guards apply inside the Python test process and do not isolate subprocesses. The hosted runner consumes Actions minutes and carries no production secrets or deploy authority.
