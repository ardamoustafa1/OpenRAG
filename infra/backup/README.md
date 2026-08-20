# Backup & Recovery Procedures

Two independent layers, because they fail differently:

| Layer | What it protects | Where it lives | Status |
|-------|------------------|----------------|--------|
| Velero volume snapshots | Whole-namespace loss, cluster rebuild | `velero-schedule.yaml` | Implemented (requires a Velero install) |
| PostgreSQL logical dumps | Table drops, bad migrations, single-tenant corruption | `postgres-cronjob.yaml` + `backup-pvc.yaml` | Implemented |
| PostgreSQL PITR (WAL archiving) | Recovery to an arbitrary second | — | **Planned — not configured, see below** |

All manifests assume the platform is installed into the `ai-platform` namespace
under a release named `ai-platform`, which is what makes the Helm-generated
Secret `ai-platform-secrets`. If you install under a different release name,
update `namespace`, `secretKeyRef.name`, and the `PGHOST`/`BACKUP_S3_ENDPOINT`
service names in `postgres-cronjob.yaml` to match.

---

## Velero volume snapshots

[Velero](https://velero.io/) backs up the stateful volumes (PostgreSQL, Qdrant,
MinIO) to an S3-compatible bucket.

### Daily snapshot schedule

`velero-schedule.yaml` snapshots every PVC in the `ai-platform` namespace at
02:00 and retains snapshots for 30 days (`ttl: 720h`).

```bash
kubectl apply -f velero-schedule.yaml
```

### Manual backup before an upgrade

```bash
velero backup create pre-upgrade-backup --include-namespaces ai-platform --wait
```

### Restore

```bash
velero restore create --from-backup pre-upgrade-backup --wait
```

---

## PostgreSQL logical dumps

`postgres-cronjob.yaml` runs `pg_dump --format=custom` nightly at 02:00, verifies
the dump is readable (`pg_restore --list`), and uploads it to object storage with
`mc mirror`. `backup-pvc.yaml` provides the 100Gi staging volume it writes to.

```bash
kubectl apply -f backup-pvc.yaml
kubectl apply -f postgres-cronjob.yaml
```

### Where dumps go

By default, to the in-cluster MinIO at `http://ai-platform-minio:9000`, bucket
`db-backups`, prefix `postgres/`, with a 30-day object lifecycle rule. Retention
is enforced **in the bucket**, not on the PVC — the PVC only keeps 3 days of
staging copies.

To ship to AWS S3 instead, point the endpoint and credentials at it — `mc`
speaks plain S3, so no manifest change is needed beyond these env vars:

```yaml
- name: BACKUP_S3_ENDPOINT
  value: "https://s3.eu-central-1.amazonaws.com"
- name: BACKUP_S3_BUCKET
  value: "acme-openrag-db-backups"
# and point BACKUP_S3_ACCESS_KEY / BACKUP_S3_SECRET_KEY at an AWS IAM key
```

### Verifying a backup ran

```bash
kubectl -n ai-platform get cronjob postgres-backup
kubectl -n ai-platform logs -l app.kubernetes.io/name=postgres-backup --tail=50
mc ls backupstore/db-backups/postgres/
```

### Restoring a dump

```bash
# 1. Pull the dump out of the bucket
mc cp backupstore/db-backups/postgres/db_20260819T020000Z.dump ./restore.dump

# 2. Restore into a scratch database first — never straight over production
kubectl -n ai-platform exec -i deploy/ai-platform-backend -- \
  pg_restore --host ai-platform-postgresql --username platform_user \
             --dbname ai_platform_restore --clean --if-exists < ./restore.dump
```

---

## PostgreSQL Point-in-Time Recovery — planned, not configured

**PITR is not currently set up.** The nightly dump means the worst-case data loss
window is up to 24 hours; a Velero snapshot narrows that to the last snapshot, not
to an arbitrary second.

Closing that gap requires continuous WAL archiving, which is *not* enabled by the
`postgresql` subchart as this chart configures it. To implement it you would need
to either:

- set `postgresql.primary.extendedConfiguration` with `archive_mode = on` and an
  `archive_command` that ships WAL segments to MinIO/S3, plus a sidecar holding
  the object-store credentials; or
- replace the subchart with an operator that does PITR natively
  (CloudNativePG and Zalando's Postgres Operator both ship WAL archiving and
  point-in-time restore out of the box).

Until one of those lands, do not promise sub-daily RPO to customers.
