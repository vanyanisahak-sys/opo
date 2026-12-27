# Production deployment and qualification

This document separates the shipped application infrastructure from the external operational work required before accepting production traffic.

## Current deployment model

USIAR's Helm chart deploys the application tier only. PostgreSQL, Redis and S3-compatible object storage are external dependencies and must be deployed, secured, monitored and backed up independently. The chart includes non-root/read-only containers, dropped Linux capabilities, seccomp, NetworkPolicies, readiness/liveness probes, HPA/PDB and ordered database role/migration hooks.

The Docker Compose topology is for local development and integration testing. It includes local PostgreSQL and Redis plus Adobe S3Mock as an S3 API emulator; it is not a public production deployment. S3Mock is not durable object storage and does not replace a managed, encrypted, versioned S3-compatible service.

## Required external services and secrets

Use managed services or a separately operated platform with equivalent controls:

- **PostgreSQL:** supported HA topology, encrypted transport with CA verification (`sslmode=verify-full`), automated backups, point-in-time recovery, least-privilege schema-owner/runtime/dispatcher/operator roles.
- **Redis:** authenticated TLS endpoint, persistence and HA/failover appropriate to the queue's recovery objective.
- **Object storage:** HTTPS, versioning, server-side encryption, IAM credentials limited to the artifact bucket, lifecycle/retention and tested restore.
- **Secret manager:** Kubernetes Secret integration through External Secrets Operator, Secrets Store CSI or an approved Vault integration. Do not commit secrets or pass raw secret values via Helm CLI flags.
- **Model providers:** store provider credentials separately and mount them only into worker pods. Define approved endpoints, data handling and spend controls before enabling source-context transfer.

The app Secret must provide the keys documented in [the Helm chart runbook](../deploy/helm/usiar/README.md). At minimum, confirm that API pepper and metrics tokens contain at least 32 random bytes and remain consistent across replicas. Rotating the API pepper invalidates existing API-key digests unless keys are reissued in a controlled migration.

## Release and installation

1. Use the release workflow's immutable image digest. Verify the Cosign signature and build provenance according to the workflow's GitHub OIDC identity; record the SBOM and digest in the deployment change.
2. Set `image.repository`, `image.tag` and preferably the deployment's digest-pinning mechanism in a reviewed values overlay. Do not deploy a mutable `latest` tag.
3. Configure external service endpoints, object-store SSE mode, secret names, exact `networkPolicy.externalEgressRules`, ingress class/hosts/TLS, observability labels and production replica/resource settings.
4. Run `helm lint deploy/helm/usiar` and render the chart with the same values overlay used for the release.
5. Install or upgrade with a controlled rollout:

```bash
helm upgrade --install usiar deploy/helm/usiar \
  --namespace usiar-system --create-namespace \
  --values values.production.yaml \
  --wait --timeout 15m
```

The Helm hooks bootstrap restricted database roles, apply migrations as the schema owner and reapply least-privilege grants before application Deployments are updated. Failed hooks block the release; inspect their logs before retrying. Do not assume an application rollback reverses a database migration.

## Network and access controls

- Keep API ingress behind TLS and an authentication/rate-control layer. Use only explicitly approved CORS origins.
- Configure exact NetworkPolicy egress for PostgreSQL, Redis, object storage, DNS, OTLP and approved model-provider endpoints. The chart intentionally does not enable blanket external egress.
- Keep the operator database role out of API/worker pods. Do not mount model-provider credentials into API or dispatcher pods.
- Do not mount the Docker socket or use privileged Docker-in-Docker in the Kubernetes application tier. Integrate a dedicated remote VM/microVM execution service before running hostile repositories.
- Restrict Prometheus metric access using the metrics token and scrape-secret integration.

## Smoke test and service acceptance

After the rollout, verify:

- All API, worker and dispatcher pods are ready; `/health/ready` reports database, Redis and object storage healthy.
- A least-privilege tenant key can upload a small test project, read only its own project, submit an idempotent research job, fetch its result and request cancellation.
- A second tenant cannot read the first tenant's project, job, artifact or knowledge records.
- Telemetry ingestion redacts secret-like keys and duplicate event submissions are idempotent.
- Outbox dispatch and RQ processing recover after Redis/worker restarts without losing committed submissions or cross-tenant access.
- Metrics and traces arrive in the monitoring stack without exposing request bodies, API keys or model credentials.
- Key revocation and rotation, backup restore, PostgreSQL PITR, Redis failover, object-store version restore and application rollback have been exercised.

Do not accept live traffic until load testing, cross-tenant security testing, dependency/image scanning, backup/restore, incident response and rollback drills meet the service owner's SLO and RPO/RTO requirements.

## Not yet certified by this repository

A passing CI run and a valid Helm template do not prove a production cluster exists or is healthy. No customer cluster, production DNS/ingress, managed database, Redis HA, external object store, secret manager or model-provider account is provisioned by the repository. Live deployment, penetration testing, load/chaos testing, backup/restore and SLO sign-off must be performed in the target environment.
