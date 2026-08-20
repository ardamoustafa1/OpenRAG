# Vault-backed Secrets (optional)

By default OpenRAG reads all secrets from environment variables / `.env`
(`SECRETS_PROVIDER=env`). For deployments that need centralized secret
storage, access-controlled rotation, and an audit trail of who read what and
when, set `SECRETS_PROVIDER=vault` to source secrets from HashiCorp Vault
instead.

This directory ships a **dev-mode** Vault container for local evaluation.
Production deployments should run Vault properly initialized, unsealed, and
in HA mode outside of this compose file (or point `VAULT_ADDR` at an
existing enterprise Vault cluster) — dev mode auto-unseals with a fixed root
token and is not suitable for production use.

## Quick start

1. Start Vault alongside the rest of the stack:

   ```bash
   make up-vault
   ```

2. Seed the backend's secrets (only fields you pass are Vault-managed —
   anything you omit falls back to the environment as usual):

   ```bash
   VAULT_ADDR=http://localhost:8200 \
   VAULT_TOKEN=dev-only-root-token \
   SECRET_KEY=$(openssl rand -hex 32) \
   ./infra/vault/seed-secrets.sh
   ```

3. Point the backend at Vault and restart it:

   ```bash
   SECRETS_PROVIDER=vault VAULT_TOKEN=dev-only-root-token make restart
   ```

   `make logs-backend` should show `Applied Vault secret overrides
   fields=[...]` on startup.

## Rotating `SECRET_KEY`

1. Generate a new key: `NEW_KEY=$(openssl rand -hex 32)`.
2. Re-seed Vault, moving the current key to `SECRET_KEY_PREVIOUS`:

   ```bash
   VAULT_ADDR=http://localhost:8200 VAULT_TOKEN=dev-only-root-token \
     SECRET_KEY="$NEW_KEY" \
     SECRET_KEY_PREVIOUS="<the old SECRET_KEY value>" \
     ./infra/vault/seed-secrets.sh
   ```

3. Restart the backend. New JWTs and newly-encrypted database columns use
   `SECRET_KEY` immediately; sessions and database rows created under the
   old key keep validating/decrypting against `SECRET_KEY_PREVIOUS` until
   they naturally expire or are re-encrypted (see `app/core/security.py`
   `decode_token_with_rotation` and `app/models/types.py` `EncryptedString`).
4. Once nothing depends on the old key anymore, drop `SECRET_KEY_PREVIOUS`
   and re-seed.

## What's Vault-managed

See `VAULT_MANAGED_FIELDS` in `backend/app/core/secrets.py` for the
authoritative list: `SECRET_KEY`, `SECRET_KEY_PREVIOUS`, `ENCRYPTION_KEY`,
`ENCRYPTION_KEY_PREVIOUS`, `JWT_PRIVATE_KEY`, `JWT_PUBLIC_KEY`,
`JWT_PUBLIC_KEY_PREVIOUS`, `DATABASE_URL`, `MINIO_SECRET_KEY`,
`SMTP_PASSWORD`, `STRIPE_API_KEY`, `STRIPE_WEBHOOK_SECRET`,
`LANGFUSE_SECRET_KEY`.

## Running Vault in production

The container this directory ships (`docker-compose.yml`'s `vault` service,
`--dev` mode) is explicitly **not** what you point `VAULT_ADDR` at in
production — dev mode stores everything in memory, auto-unseals with a
single well-known root token (`dev-only-root-token`), and loses all secrets
on restart. None of that is acceptable outside local evaluation.

A production-appropriate Vault deployment differs in four ways:

1. **Real storage backend.** Dev mode is in-memory. Use Vault's integrated
   Raft storage (3-5 node cluster, HA out of the box, no external DB
   dependency) or an external backend (Consul). See HashiCorp's
   [Raft storage reference](https://developer.hashicorp.com/vault/docs/configuration/storage/raft).

2. **Auto-unseal via a cloud KMS, not a static root token.** Configure a
   `seal "awskms"` / `seal "gcpckms"` / `seal "azurekeyvault"` stanza in
   Vault's config so unseal keys are held by your cloud provider's KMS
   instead of operators manually running `vault operator unseal` after every
   restart:

   ```hcl
   seal "awskms" {
     region     = "eu-central-1"
     kms_key_id = "alias/openrag-vault-unseal"
   }
   ```

3. **AppRole auth for the backend, not a shared root/static token.** Create
   a policy scoped to exactly the KV path this app reads, and an AppRole
   bound to it — the backend authenticates with a `role_id`/`secret_id` pair
   (short-lived, rotatable) instead of holding a root token:

   ```bash
   vault policy write openrag-backend - <<'EOF'
   path "secret/data/openrag/backend" {
     capabilities = ["read"]
   }
   EOF

   vault auth enable approle
   vault write auth/approle/role/openrag-backend \
     token_policies="openrag-backend" \
     token_ttl=1h token_max_ttl=4h
   ```

   In Kubernetes, prefer the [Vault Agent Injector](https://developer.hashicorp.com/vault/docs/platform/k8s/injector)
   or the [Vault CSI provider](https://developer.hashicorp.com/vault/docs/platform/k8s/csi)
   over passing `VAULT_TOKEN` as a pod env var at all — the sidecar/CSI mount
   handles AppRole login and token renewal for you, so no long-lived Vault
   token ever sits in a Secret or env var.

4. **Namespace/mount isolation per environment.** Use separate
   `VAULT_KV_MOUNT`/`VAULT_SECRET_PATH` (or a Vault Enterprise namespace via
   `VAULT_NAMESPACE`) per environment (staging vs. production) so a
   misconfigured staging deploy can't read production secrets.

None of this can be safely automated by a generic install script — the KMS
key, the network topology, and the auth backend are specific to your cloud
and org. Treat `infra/vault/seed-secrets.sh` and the `docker-compose.yml`
`vault` service as a working **reference** for the KV schema and env-var
contract only; stand up the actual production cluster with your
infrastructure-as-code tooling of choice (Terraform's `hashicorp/vault`
provider is the common path) and point `VAULT_ADDR`/`VAULT_TOKEN` (or better,
AppRole credentials via Vault Agent) at it.
