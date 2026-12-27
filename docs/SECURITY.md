# Security model and non-goals

## Trust boundaries

- Repository files, uploaded archives, telemetry, logs, issue text, retrieved documents, model responses and proposed patches are untrusted input.
- Secrets and credentials must not be committed, logged, or included in prompts or knowledge records.
- LLM-generated shell commands are never executed by the core.
- Plugins execute in-process and are trusted extensions; there is no out-of-process plugin isolation.
- Docker daemon access is privileged. A local container is defense-in-depth, not a security boundary equivalent to a disposable VM/microVM.

## Service safeguards implemented

- API access uses high-entropy API keys stored as keyed HMAC digests, explicit scopes and expiration. Tenant/key provisioning is an offline operator function. A key cannot revoke itself through the regular API.
- PostgreSQL tenant-owned tables use forced row-level security. The API, dispatcher and operator database roles are separate non-superuser roles without `BYPASSRLS`.
- The API sets transaction-local tenant identity, checks the runtime database role before outbox writes, and scopes project/job/knowledge/telemetry operations by tenant.
- The API records audit events for sensitive operations. Research-job submission commits the job and outbox event in one database transaction.
- A separate dispatcher role processes the outbox; the API role can select only its own outbox metadata columns, not event payloads. The dispatcher is isolated from API credentials.
- API request and upload bodies are bounded, including chunked bodies. Project archives are checked for traversal, absolute paths, links, special files, duplicate entries, credential paths, file count and unpacked-size limits.
- Project artifacts are SHA-256 recorded and checked again when a worker downloads them from object storage.
- Redis-backed rate limiting fails closed when Redis is unavailable. CORS is opt-in with an explicit origin allowlist; metric scraping requires a bearer token in production.
- Authentication responses do not distinguish missing, expired and incorrect keys. Request logs avoid logging request bodies, and HTTP responses include security headers.
- Production settings require PostgreSQL with `sslmode=verify-full`, a sufficiently strong API-key pepper and metrics token, HTTPS object storage, changed credentials and server-side encryption.

## Research and sandbox safeguards

- Source contents are omitted from model prompts by default. Excerpts require explicit opt-in, are bounded and pass through best-effort literal redaction.
- Static-analysis findings and model-generated knowledge begin as untrusted/proposed evidence; a reviewer must explicitly accept or reject them.
- Patch verification validates paths, rejects binary and mode/symlink changes, runs `git apply --check`, and applies only inside a disposable copy.
- The opt-in Docker runner requires a digest-pinned image, disables networking, runs unprivileged, drops Linux capabilities, applies resource limits, excludes common secrets, avoids mounting the Docker socket and attempts to force-remove timed-out containers.

## Operational limitations

- The source-context redactor is not a complete secret scanner and may miss custom formats, generated credentials or unknown key names. Use dedicated secret scanning and inspect any data sent to model providers.
- The service currently records a cancellation request; it does not guarantee immediate interruption of an already running research call. Durable checkpoints and stale-worker recovery still need implementation.
- The worker does not receive a Docker socket in the Kubernetes chart. Run untrusted repository execution only through a separately designed and operated remote VM/microVM sandbox; do not add a Docker socket mount to application pods.
- The hosted research API returns HTTP 501 when patch verification is requested because the remote sandbox service does not exist yet. Legacy queued jobs carrying those fields fail permanently rather than being reported as verified.
- The hosted API currently returns HTTP 501 for patch-verification requests because a remote sandbox provider is not implemented. Legacy queued tasks carrying verification fields fail permanently rather than being marked as verified. Local CLI sandbox use is separate and does not make hosted verification available.
- Production readiness also depends on external PostgreSQL/Redis/object-store availability, TLS/CA configuration, secret-manager integration, tested backup/restore and failover, retention/deletion policy, load/penetration testing and production SLOs. The repository does not prove those operational controls are live.

## Production deployment checklist

1. Store database, Redis, object-store, API pepper, metrics and model-provider secrets in an approved secret manager. Never commit rendered Secrets or put secret values in Helm values/history.
2. Require TLS with certificate verification for PostgreSQL, Redis and external object storage; enable object-store versioning and server-side encryption.
3. Configure exact NetworkPolicy egress for the data services, OTLP collector and approved model endpoints. Keep model credentials out of API and dispatcher pods.
4. Pin the container by immutable digest and verify its Cosign signature/provenance before deployment.
5. Restrict API ingress with TLS, authentication, rate controls and an explicit CORS origin allowlist.
6. Exercise cross-tenant authorization tests, key rotation/revocation, database PITR, Redis failover, artifact restore, load and rollback procedures before enabling production traffic.

## Non-goals

USIAR does not claim universal bug detection, formal proof of correctness, safe execution of arbitrary code on the host, fully autonomous source repair, or automatic deployment of model-generated changes.
