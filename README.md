# k8s-apps

Kubernetes manifests for a k3s homelab cluster (`eva01`–`eva04`), deployed via GitOps with FluxCD.

## Layout

```
bases/nfs-pvc/    # legacy, manually managed StorageClass manifests only
crds/             # raw CRD bundles + cluster-scoped extras, applied out of band
overlays/         # one directory per app — the unit Flux reconciles
  fluxcd/         # Flux itself: sources, Kustomizations, notifications, image automation
  arrs/           # retained deployment/service transformations for media apps
  redpanda/       # split into operator/ and cluster/
  cert-manager/   # chart install + config/ subdir applied after it
archive/          # decommissioned apps, kept for reference — not reconciled
docs/             # current manifest audit + historical design notes
scripts/          # offline Flux-aware validation
```

Prefer standalone Kubernetes manifests. Keep `kustomization.yaml` only for
namespace assignment, real transformations/generators, or selective inclusion.
Most existing apps still need `namespace:` because their workload manifests omit
it. ExternalSecrets are local, complete manifests with explicit namespaces; no
shared secret base or identity patches are needed.

Flux automatically discovers manifests for `overlays/argo/`,
`overlays/external-secrets/`, `overlays/cert-manager/config/`, and
`overlays/fluxcd/`. Do not place Helm values, patches, archived manifests, or other
non-resource YAML under a plain-manifest reconciliation path. Discovery is
recursive; retained child Kustomizations bound what gets included.

## How Flux is wired

`overlays/fluxcd/root-kustomization.yaml` defines `fluxcd-flux`, which reconciles
`./overlays/fluxcd`. Flux auto-discovers that root manifest and these four child
Kustomizations; each child retains namespace assignment and explicit inclusion:

| Directory | Contents |
| --- | --- |
| `sources/` | `GitRepository` (homelab, bot, td), OCI/Helm sources, the GitHub auth secret |
| `kustomizations/` | one Flux `Kustomization` per app, all pointing at `./overlays/<app>` |
| `notifications/` | Gotify provider (generic webhook) + alert on reconciliation failures |
| `images/` | `ImageRepository` / `ImagePolicy` / `ImageUpdateAutomation` |

Flux's wiring is self-managed. To inspect its offline render without contacting
the cluster:

```bash
flux build kustomization fluxcd-flux --namespace flux-system \
  --path ./overlays/fluxcd \
  --kustomization-file ./overlays/fluxcd/root-kustomization.yaml \
  --dry-run --in-memory-build
```

Use Flux-aware builds rather than `kubectl apply -k overlays/fluxcd`: the root no
longer contains a checked-in Kustomize configuration.

App Kustomizations generally use `interval: 30m`, `prune: true`,
`sourceRef: homelab-repository`, and a per-app timeout. Six use `dependsOn`:
`cert-manager-config-flux` → `cert-manager-flux`, `redpanda-cluster-flux` →
`redpanda-operator-flux`, both `decision-gateway-flux` and `event-bus-flux` →
`argo-flux`, plus Loom and NERV's platform dependencies. These resources and
relationships remain unchanged.

### Image automation

`bots`, `blog`, `nerv`, and `td` are updated automatically: an `ImagePolicy`
picks the newest tag and `ImageUpdateAutomation` commits the new digest back
to `main` under `./overlays/<app>` as `fluxcdbot`. NERV and TD use sortable UTC
timestamp tags (`YYYYMMDD-HHmmss`).

### CRDs

`crds/` is deliberately **not** reconciled by Flux — bundles are a one-time
`kubectl apply` so Flux never fights a chart over CRD ownership, and a 1.4 MB
bundle stays off the reconcile loop:

```bash
kubectl apply -f crds/external-secrets/crds.yaml
```

The `cert-manager`, `cilium`, `clickhouse-operator`, and `opentelemetry-operator`
directories are empty placeholders — those charts install their own CRDs.

Only CRD *definitions* live here. Cilium's `CiliumLoadBalancerIPPool` and
`CiliumL2AnnouncementPolicy` are custom resource *instances*, so they sit in
`overlays/cilium/lb-pool.yaml` and are reconciled by Flux like anything else.

## Applications

### Platform
- **cert-manager** — TLS certificates (+ `config/` for issuers)
- **cilium** — CNI, plus the LB IP pool (`10.14.0.230-240`) and L2 announcement policy
- **external-secrets** — controller + the `vault-store-apps` / `vault-store-core` `ClusterSecretStore`s
- **vault** — secret storage backing every `ExternalSecret`
- **cloudflared** — Cloudflare tunnel ingress
- **fluxcd** — GitOps controllers' own config

### Data & Messaging
- **db** — CloudNativePG cluster, databases, scheduled backups
- **redis** — cache
- **clickhouse** — ClickHouse cluster for SigNoz
- **redpanda** — operator + cluster
- **event-bus** — Argo `Application` pointing at the eventbus repo
- **decision-gateway** — Argo `Application` pointing at the Decision Gateway Kubernetes manifests
- **garage** — S3-compatible object storage

### Observability
- **signoz** — full-stack observability (traces, metrics, logs) + MCP server
- **grafana** — dashboards

### Media
- **arrs** — sonarr, radarr, readarr, bazarr, prowlarr, transmission, flaresolverr, shared ingress
- **paperless** — document management

### Apps & Tools
- **argo** — Argo CD (projects, repositories)
- **atlantis** — Terraform PR automation
- **atuin** — shell history sync
- **authentik** — SSO / identity provider
- **blog** — personal blog
- **bots** — twitch bot
- **cronjobs** — scheduled tasks (meal notifier)
- **excalidraw** — whiteboarding
- **forgejo** — git hosting
- **gotify** — push notifications (also Flux's alert sink)
- **home-assistant** — home automation (`hoa-flux`)
- **n8n** — workflow automation
- **nerv** — private Kubernetes incident investigation agent
- **nocodb** — no-code database
- **degoog** — metasearch
- **td** — task manager
- **umami** — web analytics

## Conventions

- **Secrets** come from Vault via `ExternalSecret` — never committed. Most use
  the key `apps/<namespace>` against `vault-store-apps`; `db` uses `core/db`
  against `vault-store-core`.
- **HTTP routing** uses Gateway API `HTTPRoute`. Internal HTTPS routes attach to
  `kube-system/traefik`, listener `websecure`, with hosts under
  `*.int.mvaldes.dev`. Add app namespaces to the Gateway listener allowlist.
  Atlantis uses the `web` listener; agentgateway's internal routes attach to its
  own Gateway. Forgejo SSH remains a Traefik `IngressRouteTCP`.
- **Ingress from the internet** is the cloudflared tunnel (HTTP only — the
  Cloudflare edge will not carry raw TCP). Anything needing a real port, like
  forgejo's SSH, takes a `LoadBalancer` on the cilium pool and is reached over
  the LAN or the tailnet.
- **Storage** is NFS (`nfs-k8s`, `nfs-k8s-keep` for retained data). PVCs stay as
  local per-app manifests — the fields a shared base would centralize are
  immutable on a bound PVC. See `docs/kustomize-layout.md` §3.6.
- **Commits** follow conventional commits.

## Notes

- See [the manifest audit](docs/kustomize-common-patterns.md) for retained
  Kustomizations, discovery boundaries, and the PR #152 equivalence results.
  `docs/kustomize-layout.md` is a historical proposal, not current guidance.
- `bases/nfs-pvc/storageclass.yaml` remains manually managed and outside Flux;
  its unused PVC template and Kustomize wrapper were removed, not the classes.
- `overlays/db` is Flux-managed. `overlays/redis` is a manual build target.
- `overlays/fluxcd/kustomizations/agentgateway.yaml` exists but is not included
  by that directory's Kustomization. Validation builds the app separately;
  this refactor deliberately does not activate its Flux reconciliation.

## Validate before pushing

Requires Python 3.12+, PyYAML, Flux CLI 2.10.1, and Kustomize 5.8.3. CI installs
pinned versions; no kubeconfig or cluster access is needed.

```bash
python3 -m unittest discover -s scripts -p 'test_*.py' -v
python3 scripts/validate-manifests.py --output /tmp/k8s-apps-before
# Make changes, then compare the same reconciliation paths:
python3 scripts/validate-manifests.py --output /tmp/k8s-apps-after \
  --compare /tmp/k8s-apps-before
```

The validator follows Flux Kustomization resources emitted by the root build,
using `flux build ... --dry-run --in-memory-build` for both plain manifests and
Kustomize directories. It also builds remaining local overlay Kustomizations
(including Argo workloads and manual apps), rejects duplicate identities, and
compares resource identities and full normalized objects when `--compare` is
provided. Only YAML document/map ordering is ignored, not list order or values.
Snapshot output must stay outside the repository to avoid discovery accidents.

SOPS ciphertext is compared without decryption; cluster-backed substitutions
fail closed rather than silently claiming equivalence. Remote Kustomize
resources still require network access and may change when following `main`.
Archives and out-of-band `crds/` are not active reconciliation paths and are
excluded from CI. The archived Knative build has a pre-existing duplicate-CRD
failure. No schema validation against a live API server is performed.
