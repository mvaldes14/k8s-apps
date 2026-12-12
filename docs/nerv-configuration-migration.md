# NERV YAML configuration migration

NERV's non-secret runtime settings are configured in `overlays/nerv/configmap.yaml` as the versioned `config.yaml` document. The Deployment mounts that file read-only at `/etc/nerv/config.yaml` and starts NERV with `--config /etc/nerv/config.yaml`. Admission limits, detection policy, model selection, token budgets, notifications, remediation targets, and telemetry retain their prior effective values.

Credentials remain in the External Secrets Operator-managed `nerv-secrets` Secret from Vault. The ConfigMap contains only environment variable names for secret references, never credential values. Do not move secret material into this repository.

Stakater Reloader is configured on the Deployment for `nerv-config` and `nerv-secrets`. Updating the ConfigMap therefore triggers a controlled rollout. No database, RBAC, networking, ingress, persistence, or resource-allocation changes are part of this migration.

## Rollback

Revert the configuration/deployment change in Git and allow Flux to reconcile the prior revision. Reloader will restart NERV with the restored ConfigMap. If an immediate rollback is needed, `kubectl rollout undo deployment/nerv -n nerv` can restore the previous ReplicaSet, but Flux may reconcile the current Git revision again; revert Git promptly as the durable rollback. No database migration is involved.

## Removed obsolete settings

The old Decision Gateway and quality-review integration settings are no longer supported by NERV and were removed from the workload ConfigMap. The unused tool-route decision name/version variables were removed as well. Vault/ESO secret extraction remains unchanged because it imports a shared secret payload and the manifests do not enumerate individual Vault keys; remove obsolete Vault keys separately only after confirming their consumers across the secret source.
