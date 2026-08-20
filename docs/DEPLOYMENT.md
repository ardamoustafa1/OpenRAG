# Production Deployment Guide

The Enterprise RAG Platform is built to be deployed on any CNCF-certified Kubernetes cluster. This guide details the steps required to deploy the system securely with High Availability (HA).

## 1. Prerequisites

- Kubernetes Cluster (v1.28+)
- Helm 3.x
- **cert-manager** installed (for TLS).
- **External Secrets Operator** (optional, but highly recommended).
- **NVIDIA GPU Nodes** (Required if using vLLM for local LLM inference).

---

## 2. Helm Configuration (`values.yaml`)

The platform is distributed as an umbrella Helm chart (`infra/helm/ai-platform`). Before deploying, customize your `values.yaml` file.

### Overriding Resource Limits & GPUs
If you are deploying local models via `vLLM`, you must ensure your Kubernetes cluster has GPU node pools and the NVIDIA device plugin installed.

```yaml
vllm:
  enabled: true
  model: "Qwen/Qwen2.5-72B-Instruct-AWQ"
  gpuNodeSelector:
    accelerator: nvidia-gpu
  resources:
    limits:
      nvidia.com/gpu: "2" # Number of GPUs to allocate to vLLM
```

### High Availability (HPA)
The API and Frontend can automatically scale based on CPU pressure. Ensure `metrics-server` is running in your cluster.

```yaml
backend:
  autoscaling:
    enabled: true
    minReplicas: 3
    maxReplicas: 20
    targetCPUUtilizationPercentage: 75
```

---

## 3. Secrets Management

Do **not** commit sensitive keys (e.g., `SECRET_KEY`, `MINIO_SECRET_KEY`) in plain text to your repository.

> **Production requires RS256, not HS256.** `ENVIRONMENT=production` makes the
> backend refuse to start with `ALGORITHM=HS256` (`backend/app/core/config.py`,
> `validate_prod_algorithm`). Generate an RSA keypair and set `ALGORITHM=RS256`
> plus `JWT_PRIVATE_KEY`/`JWT_PUBLIC_KEY` (see `docs/ENV_VARS.md`) *before*
> deploying — otherwise every backend pod crash-loops on startup:
> ```bash
> openssl genrsa -out jwt_private.pem 2048
> openssl rsa -in jwt_private.pem -pubout -out jwt_public.pem
> ```
> Also set `ENCRYPTION_KEY` (must differ from `SECRET_KEY`) — it's required
> unconditionally, not just in production.

### Method A: Native Kubernetes Secrets (Simpler)
The Helm chart generates its own Secret named `<release-name>-ai-platform-secrets`
by default (see `infra/helm/ai-platform/templates/secret.yaml` and
`_helpers.tpl`'s `ai-platform.fullname`) — for a release installed as
`helm install openrag ...`, that's `openrag-ai-platform-secrets`. Populate the
chart's own secret via `values.yaml`/`--set`, or with `kubectl create secret`
under that exact name if you're pre-creating it:

```bash
kubectl create secret generic openrag-ai-platform-secrets \
  --from-literal=SECRET_KEY=$(openssl rand -hex 32) \
  --from-literal=ENCRYPTION_KEY=$(openssl rand -hex 32) \
  --from-literal=JWT_PRIVATE_KEY="$(cat jwt_private.pem)" \
  --from-literal=JWT_PUBLIC_KEY="$(cat jwt_public.pem)" \
  --from-literal=POSTGRES_PASSWORD=SuperSecure123 \
  --from-literal=MINIO_SECRET_KEY=MinioAdminKey!
```
Run `helm template . | grep -A2 "kind: Secret"` against your actual release
name/values to confirm the exact name before creating it by hand.

### Method B: External Secrets Operator (Enterprise Standard)
Integrate with AWS Secrets Manager, GCP Secret Manager, or HashiCorp Vault. Create an `ExternalSecret` custom resource:

```yaml
apiVersion: external-secrets.io/v1beta1
kind: ExternalSecret
metadata:
  name: platform-secrets
spec:
  refreshInterval: "1h"
  secretStoreRef:
    name: vault-backend
    kind: ClusterSecretStore
  target:
    name: openrag-ai-platform-secrets # <release-name>-ai-platform-secrets
  data:
  - secretKey: SECRET_KEY
    remoteRef:
      key: openrag/prod/api
      property: SECRET_KEY
```

---

## 4. TLS & Ingress Configuration

The Helm chart includes a `traefik` IngressRoute configuration. You must have `cert-manager` configured to issue certificates automatically (e.g., via Let's Encrypt).

Update your `values.yaml`:

```yaml
ingress:
  enabled: true
  className: "traefik"
  tls:
    enabled: true
    secretName: "platform-tls-secret" # cert-manager will populate this
  hosts:
    backend: "api.yourcompany.com"
    frontend: "app.yourcompany.com"
```

Create a `Certificate` CRD pointing to your ClusterIssuer:

```yaml
apiVersion: cert-manager.io/v1
kind: Certificate
metadata:
  name: openrag-cert
spec:
  secretName: platform-tls-secret
  issuerRef:
    name: letsencrypt-prod
    kind: ClusterIssuer
  dnsNames:
  - "app.yourcompany.com"
  - "api.yourcompany.com"
```

---

## 5. Deployment Execution

Once `values.yaml` is configured and secrets are primed, deploy the stack:

```bash
helm upgrade --install openrag infra/helm/ai-platform \
  -f values-prod.yaml \
  --namespace openrag-prod \
  --create-namespace \
  --atomic \
  --timeout 10m
```

Check the status of all pods:

```bash
kubectl get pods -n openrag-prod -w
```

## 6. Post-Deployment (Migrations)

Wait for the `postgresql` pod to reach `Running` state, then execute Alembic migrations inside one of the backend pods:

```bash
BACKEND_POD=$(kubectl get pods -n openrag-prod -l app.kubernetes.io/component=backend -o jsonpath='{.items[0].metadata.name}')

kubectl exec -it $BACKEND_POD -n openrag-prod -- alembic upgrade head
```

The system is now live and ready to accept traffic.
