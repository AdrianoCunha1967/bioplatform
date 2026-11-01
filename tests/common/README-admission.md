# Experimental document admission fixture

`admission_candidate.py` is a synthetic test fixture, not a runtime executor. It combines payload integrity, a public document-binding recheck and a simulated authorization decision. Its tests use fake clients and issue no external requests; the check invokes its injected document consumer, which could perform reads if wired to a real transport. It must not be wired into Paperclip, Drive, n8n or an agent.

The document lookup is in-memory, process-local and not thread-safe. Its caller and the supplied authority callback are not authenticated. A successful check neither proves an external provider's current authorization nor closes the time gap between checking and acting; it offers no durable intent, locking, fencing, recovery or exactly-once guarantee. Production requires independent, reviewed implementations of identity, per-operation authorization, persistence, concurrency and reconciliation, plus the Master recovery gates.

Run `python3 -m unittest tests.common.test_admission_candidate` or the full offline test discovery. Tests use synthetic fixtures. The CI Python socket interception is not a network sandbox for subprocesses or other APIs.
