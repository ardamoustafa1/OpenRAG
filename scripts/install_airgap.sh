#!/usr/bin/env bash
# OpenRAG Air-Gap Deployment Packager
#
# Packages every image the production stack (docker-compose.yml +
# docker-compose.deploy.yml) actually needs, plus every bind-mounted config
# file, into a single tarball that install_offline.sh can bring up with no
# network access. This mirrors the image list in docker-compose.yml exactly —
# keep the two in sync when either changes.

set -euo pipefail

echo "Starting OpenRAG air-gap packaging..."

BUNDLE_DIR="openrag_airgap_bundle"
OPENRAG_IMAGE_TAG="${OPENRAG_IMAGE_TAG:-latest}"
rm -rf "$BUNDLE_DIR"
mkdir -p "$BUNDLE_DIR/images" "$BUNDLE_DIR/config"

# 1. Every third-party image the compose stack pulls (kept in sync with
#    docker-compose.yml's `image:` lines).
THIRD_PARTY_IMAGES=(
  "traefik:v3.0"
  "pgvector/pgvector:pg16"
  "redis/redis-stack-server:7.2.0-v10"
  "qdrant/qdrant:v1.10.1"
  "minio/minio:RELEASE.2024-06-13T22-53-53Z"
  "hashicorp/vault:1.17"
  "ollama/ollama:0.1.32"
  "prom/prometheus:v2.53.0"
  "oliver006/redis_exporter:v1.62.0"
  "prometheuscommunity/postgres-exporter:v0.15.0"
  "prom/node-exporter:v1.8.2"
  "grafana/grafana:11.1.0"
  "grafana/loki:2.9.2"
  "grafana/promtail:2.9.2"
  "postgres:16-alpine"
  "langfuse/langfuse:2.55.0"
  "ghcr.io/berriai/litellm:main-v1.35.0"
)

# 2. OpenRAG's own images (built by release.yml, pulled by docker-compose.deploy.yml).
OPENRAG_IMAGES=(
  "ghcr.io/ardamoustafa1/openrag/backend:${OPENRAG_IMAGE_TAG}"
  "ghcr.io/ardamoustafa1/openrag/frontend:${OPENRAG_IMAGE_TAG}"
)

ALL_IMAGES=("${THIRD_PARTY_IMAGES[@]}" "${OPENRAG_IMAGES[@]}")

echo "Pulling ${#ALL_IMAGES[@]} images..."
for img in "${ALL_IMAGES[@]}"; do
  echo "  pulling $img"
  docker pull "$img"
done

echo "Saving images to tarballs..."
for img in "${ALL_IMAGES[@]}"; do
  # image:tag -> image_tag.tar (strip repo path separators/colons)
  safe_name="$(echo "$img" | tr '/:' '__')"
  docker save -o "$BUNDLE_DIR/images/${safe_name}.tar" "$img"
done

# 3. Compose files — the deploy override is what actually gets run offline
#    (image-only, no build context; the airgap bundle carries no source tree).
cp docker-compose.yml "$BUNDLE_DIR/"
cp docker-compose.deploy.yml "$BUNDLE_DIR/"

# 4. Every config file the compose stack bind-mounts at runtime.
mkdir -p "$BUNDLE_DIR/config/prometheus" "$BUNDLE_DIR/config/litellm" \
         "$BUNDLE_DIR/config/promtail" "$BUNDLE_DIR/config/grafana"
cp infra/prometheus/prometheus.yml "$BUNDLE_DIR/config/prometheus/"
cp infra/prometheus/alerts.yml "$BUNDLE_DIR/config/prometheus/"
cp infra/prometheus/sla-rules.yaml "$BUNDLE_DIR/config/prometheus/"
cp infra/litellm/config.yaml "$BUNDLE_DIR/config/litellm/"
cp infra/promtail/config.yml "$BUNDLE_DIR/config/promtail/"
cp -r infra/grafana/provisioning "$BUNDLE_DIR/config/grafana/"

# 5. .env.example — the operator fills this in and renames it to .env before
#    running install_offline.sh. Ship it instead of a real .env (never bundle
#    live secrets into a distributable artifact).
cp .env.example "$BUNDLE_DIR/"

# 6. Offline installer: loads every saved image, then brings the stack up
#    from docker-compose.deploy.yml (image-only — no `docker build`, since no
#    source tree is included in the bundle).
cat << 'EOF' > "$BUNDLE_DIR/install_offline.sh"
#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

echo "Loading Docker images..."
for img in images/*.tar; do
    docker load -i "$img"
done

if [ ! -f .env ]; then
    echo "No .env found. Copy .env.example to .env and fill in every"
    echo "CHANGE_ME_ value first (see docs/ENV_VARS.md), then re-run this script."
    exit 1
fi

echo "Starting docker compose (image-only, no build)..."
docker compose -f docker-compose.yml -f docker-compose.deploy.yml up -d

echo "OpenRAG is now running in air-gap mode."
EOF

chmod +x "$BUNDLE_DIR/install_offline.sh"

# 7. Compress bundle.
echo "Compressing bundle..."
BUNDLE_FILE="openrag_airgap_${OPENRAG_IMAGE_TAG}.tar.gz"
tar -czf "$BUNDLE_FILE" "$BUNDLE_DIR"
rm -rf "$BUNDLE_DIR"

echo "Success: '$BUNDLE_FILE' is ready for offline distribution."
