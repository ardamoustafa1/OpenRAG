#!/bin/bash
set -e

echo "======================================"
echo "Enterprise AI Platform Installer"
echo "======================================"

read -p "Enter Base Domain (e.g., platform.internal.corp): " DOMAIN
read -p "Enter Super Admin Email: " ADMIN_EMAIL

CHART_DIR="../../helm/ai-platform"
WORKDIR="$(mktemp -d)"
trap 'rm -rf "$WORKDIR"' EXIT

# SECRET_KEY / ENCRYPTION_KEY are generated once by the chart itself (see
# templates/secret.yaml — it looks up any existing Secret on upgrade so
# these never rotate under you). What the chart can't safely auto-generate
# is the RSA keypair the backend requires for JWT signing in production
# (ENVIRONMENT=production rejects HS256 outright), or MinIO's password.
DB_PASSWORD=$(openssl rand -base64 24)
MINIO_PASSWORD=$(openssl rand -base64 24)
openssl genrsa -out "$WORKDIR/jwt_private.pem" 2048 2>/dev/null
openssl rsa -in "$WORKDIR/jwt_private.pem" -pubout -out "$WORKDIR/jwt_public.pem" 2>/dev/null

echo "Adding/updating chart repositories (bitnami, qdrant)..."
helm repo add bitnami https://charts.bitnami.com/bitnami >/dev/null 2>&1 || true
helm repo add qdrant https://qdrant.github.io/qdrant-helm >/dev/null 2>&1 || true
helm repo update >/dev/null

echo "Fetching chart dependencies (postgresql, redis, qdrant, minio subcharts)..."
helm dependency build "$CHART_DIR"

echo "Deploying Helm Chart..."
helm upgrade --install ai-platform "$CHART_DIR" \
  --dependency-update \
  --namespace ai-platform --create-namespace \
  --set ingress.hosts.tenantWildcard="*.$DOMAIN" \
  --set postgresql.auth.password="$DB_PASSWORD" \
  --set minio.auth.rootPassword="$MINIO_PASSWORD" \
  --set-file secrets.jwtPrivateKey="$WORKDIR/jwt_private.pem" \
  --set-file secrets.jwtPublicKey="$WORKDIR/jwt_public.pem" \
  --wait --timeout 10m

echo "✅ Installation Complete."
echo "Access the admin panel at: https://admin.$DOMAIN"
echo "Initial Admin User: $ADMIN_EMAIL"
echo
echo "Generated Postgres/MinIO passwords and the JWT keypair are stored only"
echo "in the cluster's ai-platform-secrets Secret and this shell's now-deleted"
echo "temp dir — back up that Secret (or your secrets manager equivalent)."
