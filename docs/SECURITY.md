# Security model and non-goals

## Trust boundaries

- Repository files, logs, issue text, retrieved documents, and model responses are untrusted input.
- Secrets and credentials must not be included in prompts, source control, or knowledge records.
- LLM-generated shell commands are never executed by the core.
- Candidate patches are suggestions only. Explicit patch verification modifies only a disposable copy; no automatic source-tree mutation exists.
- Experiments require an explicitly configured isolated runner.

## Current safeguards

- Project profiling excludes common secret filenames, private key extensions, symlinks, large files, dependency trees, build products, credential directories, and hidden runtime/cache data.
- Source excerpts are only selected when the caller explicitly opts in. Excerpts are relevance-ranked, size-bounded, and passed through best-effort literal redaction before model submission.
- SQLite records have explicit trust states; `verified` requires evidence and verification records.
- Model output is size-limited, parsed as JSON, and not treated as executable instructions.
- Local HTTP API binds to loopback by default, requires a bearer token for non-loopback binding, and caps request bodies.
- Patch verification validates target paths, blocks credential paths, binary patches and mode/symlink changes, then runs `git apply --check` before applying only inside a disposable copy.
- The Docker runner is opt-in, requires a digest-pinned image, uses a disposable copy, excludes symlinks and common secret files, disables network, runs as an unprivileged UID, drops Linux capabilities, sets resource limits, mounts a temporary writable workspace, and never mounts the Docker socket.
- PostgreSQL uses forced row-level security for tenant data. The API role can append outbox events only for the active tenant; its `SELECT` policy exposes only `tenant_id` and `created_at` for that tenant so ORM `INSERT ... RETURNING` works. Event payloads remain unreadable to the API role, while a separate dispatcher role publishes queue events.

## Important limitations

Installed plugins execute as trusted code in the USIAR process; there is no out-of-process plugin isolation. The profiler and source-context redaction are not complete secret scanners. Redaction may miss custom formats, generated secrets, or unknown key names. Users should run a dedicated secret scanner and review prompt payloads. Docker daemon access is privileged and container escapes are possible. Do not run hostile workloads on a valuable host without a hardened disposable VM or remote sandbox. Resource limits are not all portable across Docker hosts. The built-in HTTP service is not production-hardened, and no internet-facing deployment should rely on it alone.

## Deployment requirements

Before exposing an API: implement authentication and per-project authorization, TLS, rate limits, audit logging, request-size limits, secret redaction, tenant isolation, retention/deletion policy, signed artifacts, and explicit approval gates. Bind local services to loopback until these controls exist.
