#!/usr/bin/env bash
# Seeds the dev-mode Vault instance with the backend's KV v2 secrets.
#
# Usage:
#   VAULT_ADDR=http://localhost:8200 VAULT_TOKEN=dev-only-root-token \
#     SECRET_KEY=$(openssl rand -hex 32) \
#     ./infra/vault/seed-secrets.sh
#
# Only fields you pass as environment variables are written — anything you
# omit simply isn't managed by Vault, and the backend keeps reading it from
# its own environment/.env as usual (see app/core/secrets.py
# VAULT_MANAGED_FIELDS for the full list of overridable fields).
set -euo pipefail

: "${VAULT_ADDR:?Set VAULT_ADDR, e.g. http://localhost:8200}"
: "${VAULT_TOKEN:?Set VAULT_TOKEN to the Vault dev root token}"
KV_MOUNT="${VAULT_KV_MOUNT:-secret}"
SECRET_PATH="${VAULT_SECRET_PATH:-openrag/backend}"

export VAULT_ADDR VAULT_TOKEN

if ! command -v vault >/dev/null 2>&1; then
  echo "error: the 'vault' CLI is required. Install it or run this inside the vault container:" >&2
  echo "  docker compose --profile vault exec vault sh" >&2
  exit 1
fi

args=()
[ -n "${SECRET_KEY:-}" ] && args+=(secret_key="${SECRET_KEY}")
[ -n "${SECRET_KEY_PREVIOUS:-}" ] && args+=(secret_key_previous="${SECRET_KEY_PREVIOUS}")
[ -n "${ENCRYPTION_KEY:-}" ] && args+=(encryption_key="${ENCRYPTION_KEY}")
[ -n "${ENCRYPTION_KEY_PREVIOUS:-}" ] && args+=(encryption_key_previous="${ENCRYPTION_KEY_PREVIOUS}")
[ -n "${JWT_PRIVATE_KEY:-}" ] && args+=(jwt_private_key="${JWT_PRIVATE_KEY}")
[ -n "${JWT_PUBLIC_KEY:-}" ] && args+=(jwt_public_key="${JWT_PUBLIC_KEY}")
[ -n "${JWT_PUBLIC_KEY_PREVIOUS:-}" ] && args+=(jwt_public_key_previous="${JWT_PUBLIC_KEY_PREVIOUS}")
[ -n "${DATABASE_URL:-}" ] && args+=(database_url="${DATABASE_URL}")
[ -n "${MINIO_SECRET_KEY:-}" ] && args+=(minio_secret_key="${MINIO_SECRET_KEY}")
[ -n "${SMTP_PASSWORD:-}" ] && args+=(smtp_password="${SMTP_PASSWORD}")
[ -n "${STRIPE_API_KEY:-}" ] && args+=(stripe_api_key="${STRIPE_API_KEY}")
[ -n "${STRIPE_WEBHOOK_SECRET:-}" ] && args+=(stripe_webhook_secret="${STRIPE_WEBHOOK_SECRET}")
[ -n "${LANGFUSE_SECRET_KEY:-}" ] && args+=(langfuse_secret_key="${LANGFUSE_SECRET_KEY}")

if [ ${#args[@]} -eq 0 ]; then
  echo "error: no secret values provided as environment variables (see script header for usage)" >&2
  exit 1
fi

vault kv put -mount="${KV_MOUNT}" "${SECRET_PATH}" "${args[@]}"
echo "Seeded ${#args[@]} secret(s) at ${KV_MOUNT}/${SECRET_PATH}"
