# M06 streaming capture — isolated offline API candidate

This candidate adds `DriveDocuments.capture_to_sink(source_id, sink_factory)` and
`DriveHTTPTransport.stream_to(path, *, params, max_bytes, write)`. No storage
backend, service, database, artifact endpoint, runtime connection, credentials or
new dependencies are installed. C1-13/C1-14 and provider/runtime/persistence gates
remain open. The existing `get_document` API still returns real materialized
`DocumentRead.content` bytes and retains its existing limits and semantics.

## API and shared access path

`capture_to_sink` returns `DocumentCapture(reference, inspection, size_bytes)` only
after successful commit. Import the new metadata record and structural protocol
as `from integrations.drive.models import DocumentCapture, CaptureSink`; existing
package exports are preserved. `DocumentCapture` contains no `content` field.
`inspection` is an immutable `DocumentInspection` retaining requested/effective
IDs, source/content MIME, tenant/company/project/policy and all dependencies.
The issued `DocumentRef` hashes the actual streamed bytes, not metadata or an
assumed provider checksum. It is never an authorization token.

Inspection, legacy reads and streaming share `_prepare_read`, which uses the
existing ancestry/subtree/shortcut/shared-drive/ACL/download-capability logic and
MIME/export routing. Streaming revalidates the full snapshot before staging and
again after EOF, immediately before commit. On a successful commit it registers
provenance in the existing process-local capture registry. Legacy evidence/output
methods may subsequently re-read via `get_document`; this change does not make
those materialized methods streaming or connect an artifact endpoint.

Transport GET and stream share fixed-origin, path/parameter/limit validation,
no-redirect handling, final status/URL verification and sanitized exceptions.
Stream reads request at most 64 KiB, including an extra-byte probe at the size
limit. The capture writer independently checks byte type, chunk/aggregate limits
and exact write count, then updates SHA-256 and size incrementally. No media body
list/join or whole-body `bytes` value is created on the streaming path. Metadata
and ACL JSON continue to materialize under the existing 1 MiB response bound and
pagination limits. The default blob/export limits remain 64 MiB/10 MiB and policy
may lower them. Zero-byte content produces its real empty SHA-256 and size zero.

A get-only transport fails before provider calls or sink creation. The experimental regional
`AuthorizedDriveTransport` provides an explicit streaming path, with its own
identity, regional-boundary and session checks. Pin and qualify that adapter in
the consuming runtime before use; a get-only wrapper remains unsupported. Base `DriveHTTPTransport.stream_to` also rejects an
inherited path when `get` has been overridden, including an instance override.
A regional/policy wrapper must implement and qualify an explicit streaming path
with its complete existing identity/refresh/lookup/region boundaries. There is
no fallback to unrestricted HTTP, replacement credential or materialized `get`.

## Trusted sink transaction contract

The trusted runtime, never an agent request, supplies `sink_factory(inspection)`.
This is a construction/admission seam, not a storage URL or factory accepted by
an HTTP request. Only the runtime can establish that it implements `CaptureSink`:
checking callable methods cannot prove backend isolation or transaction semantics.
No general-purpose sink implementation is shipped. The fixture uses only a
private stdlib temporary file and synthetic content.

1. The factory creates a fresh private stage, binds it to the authenticated
   tenant/company/project/policy and complete inspection, and retains a stable
   transaction identity for reconciliation. If creation raises, the factory owns
   cleanup of resources it allocated before returning. The caller has no handle.
2. `write(chunk) -> int` accepts the complete chunk and returns exactly its byte
   count. Partial/None/bool counts fail; no write retry occurs. Neither a prefix
   nor an unverified stage may become consumer-visible. The sink must enforce
   bounded storage, concurrency, owner permissions and appropriate quotas.
3. `commit(capture) -> None` verifies stored size and SHA-256 against the capture
   and publishes an immutable complete version atomically. Successful return must
   mean this exact transaction committed. The sink owns durable provenance,
   version binding and publication permissions; the metadata object cannot prove
   durability. Revalidation in this client precedes this call but is not an
   atomic transaction with Google or the backend.
4. Any failure/interruption **before entry into commit** invokes `abort()` once.
   Abort must be idempotent and discard the private stage. Pre-commit provider,
   size, write, hash preparation, collision, clock or access revalidation failure
   releases no capture. KeyboardInterrupt/SystemExit before commit are re-raised
   after abort; normal failures are sanitized. If abort fails, a fixed error
   requires reconciliation; this client cannot promise cleanup after backend
   failure or process termination.
5. Any failure/interruption **after entry into commit** has an unknown outcome.
   No capture is returned, no abort or automatic retry occurs, and a fixed error
   requires reconciliation of the same transaction/version. Even an integrity
   rejection inside commit is conservatively unknown to this generic caller.
   A commit may already have published a complete verified immutable object;
   calling abort cannot be assumed to undo it. A failure after commit but before
   local provenance registration is also unknown to the caller. A runtime must
   keep unknown captures inaccessible pending authenticated readback, reconcile
   objects/manifests, and account for complete orphan objects. It must never
   regenerate under a new key as a silent retry.

The sink must reject corrupt staging before publication. This adapter checks the
bytes accepted by its writer; it cannot detect a sink silently corrupting storage
without the sink's verification. Immutability, durable checksum, stable identity,
readback/recovery and private staging are required backend qualification gates.
Arbitrary callbacks that publish prefixes violate the trusted protocol.

## Bounds and remaining qualification

The API is synchronous. It adds no deadline/cancellation token, worker, queue or
retry framework. Existing socket-operation timeout remains in force (default
20 seconds, at most 60), with no overall time bound. Python interruption handling
runs only when control reaches Python; it cannot preempt blocked network/storage
I/O, a process kill or machine loss. Runtime admission must bound total duration,
concurrency, storage and cleanup, and qualify cancellation/recovery separately.

Snapshot checks are sequential. A source/root/ACL may change after its last check,
and a change during traversal may allow an internal media fetch before rejection.
This client prevents commit on an observed post-stream change; it cannot prove
no unauthorized byte ever entered private staging, nor revoke already published
content automatically. The local registry is not a durable catalog or invalidation
feed. Production still needs approved backend/region/retention/keys/backup,
authenticated consumer mapping, persistent manifests/tombstones/reconciliation,
restart and concurrent-process tests, provider/account qualification and review.
No artifact-delivery proof, HTTPS endpoint or real broker/RAB streaming is claimed.

## Synthetic checks and sources

`tests/document_access/test_stream_capture.py` exercises the real HTTP transport
and access logic against an endpoint-aware synthetic opener and private file
transaction. It covers actual metadata-only result/hash/size, bounded chunks and
Python memory (8 MiB stream, peak under 1 MiB), exact/exceeded limits, zero bytes,
short writes/write errors, provider interruptions, pre/post-stream revocation,
ancestry/ACL/revision/trash changes, native export and shortcut provenance,
staging corruption, commit unknown outcome without abort, sanitized rollback
failure, unsupported get-only/overridden transports and legacy materialized reads.
These tests do not prove backend or provider behavior.

Context7 was primary: resolved Python to `/python/cpython`, queried documented
`/python/cpython/v3.11.14` incremental hashing/read(size)/context-manager APIs.
Returned maintainer sources were
[hashlib](https://github.com/python/cpython/blob/v3.11.14/Doc/library/hashlib.rst),
[http.client](https://github.com/python/cpython/blob/v3.11.14/Doc/library/http.client.rst),
and [urllib.request](https://github.com/python/cpython/blob/v3.11.14/Doc/library/urllib.request.rst).
The available indexed version is not the local 3.12.3 runtime; local stdlib probes
and synthetic tests confirm the specific APIs used. No remote code, private
queries or provider network call was needed.
