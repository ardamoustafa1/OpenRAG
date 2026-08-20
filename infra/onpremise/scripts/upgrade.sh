#!/bin/bash
set -e

echo "Initiating platform upgrade..."

CHART_DIR="../../helm/ai-platform"

# 1. Trigger backup before upgrade
velero backup create pre-upgrade-$(date +%s) --include-namespaces ai-platform --wait

# 2. Fetch chart dependencies — a fresh checkout has no charts/*.tgz (they're
# gitignored and reproduced from Chart.lock), so this must run before every
# upgrade, not just the first install.
helm repo add bitnami https://charts.bitnami.com/bitnami >/dev/null 2>&1 || true
helm repo add qdrant https://qdrant.github.io/qdrant-helm >/dev/null 2>&1 || true
helm repo update >/dev/null
helm dependency build "$CHART_DIR"

# 3. Atomic Helm Upgrade
echo "Upgrading Helm Release..."
helm upgrade ai-platform "$CHART_DIR" \
  --dependency-update \
  --namespace ai-platform \
  --reuse-values \
  --atomic \
  --timeout 15m

# 4. Alembic Migrations
echo "Running database migrations..."
BACKEND_POD=$(kubectl get pods -n ai-platform -l app.kubernetes.io/name=backend -o jsonpath="{.items[0].metadata.name}")
kubectl exec -n ai-platform $BACKEND_POD -- alembic upgrade head

echo "✅ Upgrade completed successfully."
