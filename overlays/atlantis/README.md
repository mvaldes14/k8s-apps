# Atlantis v0.50.0 drift detection

Chart 7.9.0 keeps the existing values layout used here; review upstream chart release notes before changing chart versions. Atlantis image pinned to `v0.50.0`. Drift detection is experimental: `ATLANTIS_EXPERIMENTS=drift-detection`, `ATLANTIS_ENABLE_DRIFT_DETECTION=true`, and remediation explicitly disabled.

## Vault secret

Add `ATLANTIS_API_SECRET` to existing Vault KV entry `apps/atlantis` (the value is read by ExternalSecret's `extract`). Use a high-entropy secret; never commit its value. Pod receives it as `ATLANTIS_API_SECRET`.

## Terraform compatibility

Atlantis uses Terraform binaries via its version-management mechanism; the `mvaldes14/terraform` repository currently pins Terraform as `latest` in `mise.toml`, rather than a fixed version. Confirm the selected Terraform binary is available to the Atlantis runtime (including download egress/cache) and run `terraform version` in the pod before testing. Drift detection runs normal plan lifecycle/hooks and does not apply; review custom workflows/hooks for side effects. No `defaultTFVersion` is pinned here to preserve repository-selected Terraform version behavior.

## Manual authenticated test

After deploy and confirming the secret exists in the pod:

```sh
ATLANTIS_URL=https://atlantis.mvaldes.dev
read -rsp 'Atlantis API secret: ' ATLANTIS_API_SECRET; echo
curl -fsS -X POST "$ATLANTIS_URL/api/drift/detect" \
  -H "X-Atlantis-Token: $ATLANTIS_API_SECRET" \
  -H 'Content-Type: application/json' \
  -d '{"repository":"mvaldes14/terraform","ref":"main","type":"Github","paths":[{"directory":"cloudflare","workspace":"default"}],"include_plan_output":true}'

curl -fsS "$ATLANTIS_URL/api/drift/status?repository=mvaldes14/terraform&type=Github" \
  -H "X-Atlantis-Token: $ATLANTIS_API_SECRET"
unset ATLANTIS_API_SECRET
```

Review plan output and logs. Detection must not invoke apply or change Terraform state. Do not call `/api/drift/remediate` with `action: apply`.

## Rollback

Revert HelmRelease image tag and chart version to previous known-good values (`v0.48.2`, chart `6.16.2`), then reconcile through normal Flux GitOps. Keep API secret in Vault; no infrastructure changes are made by rollback.
