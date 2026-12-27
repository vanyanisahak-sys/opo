# USIAR Helm deployment

The Helm chart deploys the application tier into an existing Kubernetes cluster. It deliberately does not install PostgreSQL, Redis, or object storage: use managed, backed-up services with TLS, persistence, replication, and monitoring appropriate to your availability objective.

## Prerequisites

- Kubernetes 1.28+ and Helm 3.14+.
- PostgreSQL accessible to the namespace.
- Redis with persistence/HA and a TLS-capable endpoint.
- S3-compatible object storage with versioning and server-side encryption.
- A Kubernetes Secret containing runtime and operator credentials.
- An ingress controller, TLS handling, and a Prometheus Operator if ServiceMonitor is enabled.
- A NetworkPolicy-capable CNI. The chart's default policies require exact egress rules for external dependencies.

## Required Kubernetes Secret

Create the Secret outside Helm (External Secrets Operator, Secrets Store CSI Driver, Vault integration, or a controlled kubectl create secret). Never put secret contents in values.yaml or Helm release history.

At minimum, provide these keys:

- USIAR_DATABASE_URL: runtime DSN for the usiar_app PostgreSQL role; require TLS and certificate verification.
- USIAR_MIGRATION_DATABASE_URL: privileged schema-owner DSN used only by migration/bootstrap Jobs.
- USIAR_DISPATCHER_DATABASE_URL: DSN for the usiar_dispatcher role.
- USIAR_OPERATOR_DATABASE_URL: DSN for the usiar_operator role; it has no BYPASSRLS and can only access tenant and API-key provisioning tables.
- USIAR_OPERATOR_DB_PASSWORD: password used to create or reconcile the usiar_operator database role.
- USIAR_RUNTIME_DB_PASSWORD, USIAR_DISPATCHER_DB_PASSWORD and USIAR_OPERATOR_DB_PASSWORD: passwords used to bootstrap restricted roles.
- USIAR_REDIS_URL: authenticated Redis DSN with TLS for cross-zone production deployments.
- USIAR_API_KEY_PEPPER: at least 32 random bytes, stable until all API keys have been reissued.
- USIAR_OBJECT_STORE_ENDPOINT, USIAR_OBJECT_STORE_ACCESS_KEY, USIAR_OBJECT_STORE_SECRET_KEY, USIAR_OBJECT_STORE_SECURE=true, and USIAR_OBJECT_STORE_SERVER_SIDE_ENCRYPTION set to AES256 or aws:kms.
- USIAR_METRICS_TOKEN: at least 32 random bytes; configure the same value in Prometheus scrape credentials.
- Model provider credentials and role-specific endpoint/model configuration for the worker only.

The application also needs the non-secret region, bucket, OTLP endpoint, and service settings represented by Settings. Keep model-provider credentials out of API and dispatcher pods; mount them only into the worker.

## Install / upgrade

~~~bash
helm lint deploy/helm/usiar
helm template usiar deploy/helm/usiar --namespace usiar-system \
  --set secretName=usiar-app-secrets \
  --set operatorSecretName=usiar-operator-secrets \
  --set modelSecretName=usiar-model-provider-secrets \
  --set-string image.digest=sha256:<64-hex-digest>

helm upgrade --install usiar deploy/helm/usiar \
  --namespace usiar-system --create-namespace \
  --set secretName=usiar-app-secrets \
  --set operatorSecretName=usiar-operator-secrets \
  --set modelSecretName=usiar-model-provider-secrets \
  --set-string image.digest=sha256:<64-hex-digest> \
  --wait --timeout 15m
~~~

On install/upgrade the ordered Helm hooks:

1. Create or reconcile usiar_app, usiar_dispatcher and usiar_operator non-superuser, non-BYPASSRLS database roles.
2. Apply Alembic migrations using the schema-owner DSN.
3. Reapply least-privilege object/column grants, including tenant-scoped outbox metadata access for INSERT ... RETURNING.
4. Only then create/update API, worker and dispatcher Deployments.

The optional operator Job is disabled by default. Enable it only for a deliberate one-off administrative action, and provide an explicit command in Helm values. Prefer running key issuance from a secured operator terminal: the plaintext API key is emitted once by the CLI and must not be retained in Kubernetes logs.

Hook Jobs run as short-lived non-root containers with read-only roots and are removed after successful completion. Failed hooks remain available for diagnosis and block the release.

## Container image identity

For production, set `image.digest` to the SHA-256 OCI index digest of the image that passed the release workflow. The chart renders `repository@sha256:...` whenever `image.digest` is non-empty; the mutable tag is used only for development/test. The versioned chart package is built after the image has been scanned, attested and signed, and the release job writes that exact digest into the packaged `values.yaml`. Verify the image signature and provenance before upgrading a cluster.

## Prometheus monitoring

Enable the Prometheus Operator resources when the CRDs are installed in the target cluster:

~~~yaml
observability:
  serviceMonitor:
    enabled: true
    labels:
      release: kube-prometheus-stack
  prometheusRule:
    enabled: true
    labels:
      release: kube-prometheus-stack
~~~

The API ServiceMonitor uses the USIAR_METRICS_TOKEN key from the application Secret as a Bearer credential. Worker and dispatcher metrics are exposed only inside the cluster and are restricted by NetworkPolicy. The PrometheusRule template provisions alerts for API 5xx rate/latency, worker failures/duration, and outbox dispatch failures. Make sure the Prometheus Operator's serviceMonitorSelector and ruleSelector match the labels you configure.

## NetworkPolicy

The chart enables NetworkPolicies by default. It allows same-namespace service access to the expected PostgreSQL, Redis, object-store and OTLP ports, plus DNS. Set networkPolicy.externalEgressRules to explicit CIDRs/ports for managed external services. For example:

~~~yaml
networkPolicy:
  externalEgressRules:
    - to:
        - ipBlock:
            cidr: 10.20.30.0/24
      ports:
        - protocol: TCP
          port: 5432
    - to:
        - ipBlock:
            cidr: 10.20.40.10/32
      ports:
        - protocol: TCP
          port: 6379
    - to:
        - ipBlock:
            cidr: 10.20.50.0/24
      ports:
        - protocol: TCP
          port: 443
~~~

The worker must reach explicitly approved model-provider endpoints and object storage. Do not replace these entries with blanket egress. The sample rules are illustrative; configure the actual CIDRs and ports for your network.

## Scaling and reliability

- API replicas use rolling updates with maxUnavailable 0, readiness/startup/liveness probes, HPA, and PDB.
- Worker replicas process one job per pod. Scale worker replicas from CPU in the base chart; use KEDA/queue-depth scaling only where installed and validated.
- Dispatcher replicas can be greater than one because PostgreSQL outbox uses row locks with SKIP LOCKED and deterministic RQ job IDs.
- Project workspaces are pod-local emptyDir volumes and are deliberately not shared between workers.
- API, worker and dispatcher run with non-root UID 10001, read-only root filesystems, dropped Linux capabilities and seccomp RuntimeDefault.

## Production gates before live traffic

This chart is a production deployment template, not proof that your cluster is ready. Before routing production traffic:

1. Verify external PostgreSQL TLS/CA verification, backups and point-in-time recovery. Test a full restore.
2. Verify Redis persistence/HA and failover behaviour.
3. Verify object-store encryption, versioning, lifecycle/retention, and restore of both project artifacts and metadata.
4. Create a Kubernetes Secret using your secret manager, not a local file committed to Git.
5. Set exact NetworkPolicy CIDRs, ingress TLS, authentication/rate controls at the edge and approved model egress.
6. Install a hardened remote sandbox for untrusted source execution. The app chart does not mount Docker sockets or give app pods privileged host access. Do not enable Docker-in-Docker on shared app nodes.
7. Run the load, chaos, backup/restore, key-rotation and rollback drills relevant to your SLO.
8. Pin container images by digest for the actual deployment and record the image signature/SBOM from the release pipeline.

A single Helm release cannot make a single-replica external database, an unprotected secret, or an untested provider endpoint highly available.
