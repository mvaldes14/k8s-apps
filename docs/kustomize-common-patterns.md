# Manifest simplicity audit — PR #152

## Decision

Plain Kubernetes manifests by default. Kustomize only when it performs actual
customization or protects a resource boundary. Flux retains orchestration,
reconciliation, health checks, dependencies, and pruning. Repeated short
manifests are preferable to identity-only patches against a shared template.

This supersedes the earlier common-pattern audit and the shared ExternalSecret
expansion originally proposed in PR #152. Comparison baseline is that PR branch
at `7300c67`, not a live-cluster inventory. No cluster changes were applied.

## Removed abstractions

- **20 ExternalSecret JSON6902 patches**, replaced with complete local manifests
  including explicit namespaces: `agentgateway`, `atlantis`, `atuin`,
  `authentik`, `bots`, `cert-manager/config`, `cronjobs`,
  `decision-gateway/workload`, `degoog`, `garage`, `gotify`, `loom`, `n8n`,
  `nerv`, `nocodb`, `paperless`, `renovate`, `signoz`, `td`, and `umami`.
  Gotify retains its original `external-secrets.yml` filename; other apps use
  `externalsecret.yaml`. Resource names, target Secret names, Vault keys/stores,
  refresh/deletion policies, and namespaces are unchanged.
- **Atuin's HTTPRoute patch** becomes local `httproute.yaml`. It was the sole
  consumer of the HTTPRoute base, which added only identity/host indirection.
- **Three unused shared bases:** `bases/external-secret/`, `bases/http-route/`,
  and the `bases/nfs-pvc/{kustomization.yaml,pvc.yaml}` template. All resource
  references were checked before removal. `bases/nfs-pvc/storageclass.yaml`
  remains unchanged and outside reconciliation; deleting an unused PVC template
  does not authorize deleting manually managed StorageClasses.
- **Four aggregation-only Kustomizations**, replaced by Flux auto-discovery:

  | Path | Why automatic discovery is safe |
  | --- | --- |
  | `overlays/argo` | All five local YAML files are intended resources with explicit namespaces where needed; no child workload/values directories. |
  | `overlays/external-secrets` | All three local files are intended resources; no extra YAML or nested reconciliation boundary. |
  | `overlays/cert-manager/config` | All four files are intended resources; namespaces remain explicit. The parent still excludes this separately reconciled directory. |
  | `overlays/fluxcd` | Discovers the root Flux resource plus four retained child Kustomizations. Children still apply namespace assignment and their exact resource lists. |

All Flux Kustomization **resources** and HelmRelease source files are unchanged.
No changes to their paths, sources, dependencies, health checks, or Helm values.
No new source-ignore rules or reconciliation boundaries were introduced.

## Complete Kustomization audit

All **62** original `kustomization.yaml` files were reviewed, including archives.
Seven were removed: three base wrappers and four safe Flux aggregators.
The **55 retained files** (52 active/local build configurations plus three
archived configurations) are accounted for below. Paths denote directories
containing `kustomization.yaml`.

| Paths | Count | Required functionality |
| --- | ---: | --- |
| `overlays/agentgateway`, `atlantis`, `atuin`, `authentik`, `blog`, `bots`, `cilium`, `clickhouse`, `cloudflared`, `cronjobs`, `db`, `degoog`, `excalidraw`, `forgejo`, `garage`, `gotify`, `grafana`, `home-assistant`, `loom`, `n8n`, `nerv`, `nocodb`, `paperless`, `redis`, `reloader`, `renovate`, `td`, `traefik`, `trivy-operator`, `umami`, `vault` | 31 | Namespace assignment to existing workload/custom-resource manifests. Removing these would change resource namespaces. |
| `overlays/arrs/ingress` | 1 | Assigns namespace `arr`. |
| `overlays/redpanda/operator`, `overlays/redpanda/cluster` | 2 | Namespace assignment; preserve independent operator/cluster reconciliation and dependency. |
| `overlays/fluxcd/images`, `sources`, `notifications`, `kustomizations` | 4 | Namespace assignment to `flux-system`. Explicit inclusion in `kustomizations` also preserves exclusion of `agentgateway.yaml`. |
| `overlays/decision-gateway`, `overlays/event-bus` | 2 | Assign namespace `argocd` to Applications. Decision Gateway also excludes its Argo-managed workload subtree. |
| `overlays/signoz` | 1 | Namespace assignment, including resources in its `monitor` child. |
| `overlays/decision-gateway/workload` | 1 | Namespace assignment, upstream remote resources, ConfigMap generator, Deployment transformation, and deletion of upstream default definitions. `decisions/*.yaml` are generator input, not Kubernetes resources. |
| `overlays/arrs/{bazarr,flaresolverr,prowlarr,radarr,readarr,sonarr,transmission}` | 7 | Name prefixes and actual Deployment/Service transformations against `arrs/base`. Not identity-only ExternalSecret wrappers. |
| `overlays/arrs/base` | 1 | Required Kustomize build entry for the seven real transformation consumers above; not a Flux reconciliation path. |
| `overlays/cert-manager` | 1 | Selective inclusion: excludes `config/`, which must reconcile separately after controller health checks pass. |
| `overlays/signoz/monitor` | 1 | Required child build entry used by Signoz's namespace-transforming Kustomization. Ordinary Kustomize directory references do not perform Flux auto-generation. Not a separate Flux reconciliation path. |
| `archive/knative`, `archive/metallb`, `archive/searxng` | 3 | Historical, not Flux-managed. Knative lists bundles; MetalLB imports a remote base; SearXNG assigns a namespace. Audited but left untouched. |

No broad namespace-inlining rewrite or directory reorganization was performed.
Namespace assignment is meaningful functionality; removing it merely to reduce
Kustomization counts would expand the scope and risk changing workloads.

## Discovery boundaries and limitations

- **Do not remove `cert-manager/kustomization.yaml`:** recursive discovery would
  pull `config/` into controller reconciliation and bypass its `dependsOn`
  boundary. Keeping the parent is required even though its file only lists
  resources.
- **Do not auto-discover `decision-gateway/`:** that would include workload
  resources owned by Argo. Its workload's patch and decision-input YAML must
  not be treated as standalone manifests either.
- **Keep Flux child resource lists:** `agentgateway.yaml` exists but is excluded
  from `overlays/fluxcd/kustomizations/kustomization.yaml`. The app is built as a
  supplemental validation target; this refactor does not activate that resource.
  Loom and NERV already depend on `agentgateway-flux`; that dependency is not
  supplied by the root render. This existing wiring issue needs separate review;
  offline equivalence does not prove the dependency exists in the live cluster.
- **Keep namespace transforms:** most app manifests still rely on them. In
  particular, `degoog` deploys to `search`, `home-assistant` to `hoa`, and media
  ingress to `arr`; directory names are not namespace defaults.
- **Archives, raw CRDs, and legacy StorageClasses** remain outside every active
  Flux path. Do not create a root-wide recursive reconciliation path.
- **Plain directories must stay manifest-only:** adding Helm values, patches,
  sample YAML, or an unrelated subdirectory can change discovery or fail builds.
  Use an explicit resource list when selective inclusion becomes necessary.
- **Mutable remote input:** Decision Gateway's Argo workload imports upstream
  `main`. The before/after outputs matched in this run. Future differences must
  be investigated, not normalized away. No upstream ref was changed here.

## Validation and file counts

Baseline captured **before changing manifests** with the actual Flux CLI's
`build kustomization --dry-run --in-memory-build`, starting at
`overlays/fluxcd/root-kustomization.yaml` and following emitted Flux resources.
This follows resource inclusion, not a blind grep of all Flux CR files.

One-time migration results (before the temporary comparison tooling was removed):

- **47 active Flux reconciliation paths**, **291 rendered resources**, before
  and after. Full normalized objects and identities match, including Flux's
  ownership labels. No missing, added, duplicated, or modified resources, and
  no cross-path duplicate ownership.
- **9 supplemental Kustomize builds** also match: `agentgateway`, `arrs/base`,
  `decision-gateway/workload`, the four Flux children, `redis`, and
  `signoz/monitor`.
- The temporary comparison tool passed **13 regression tests**, including
  offline Flux auto-generation, selective inclusion, duplicate identities, and
  value/name/namespace/path changes. That tool and its tests were subsequently
  removed: permanent CI does not need a custom Python validation framework.
- All **52 remaining non-archive Kustomizations** build. The archived MetalLB
  and SearXNG builds pass. Archived Knative has a **pre-existing duplicate CRD**
  (`images.caching.internal.knative.dev`) across its bundles; unchanged and not
  included in active CI.
- SOPS decryption settings occur in seven Flux resources. Dry-run does not
  decrypt; encrypted Secret content and decryption configuration are unchanged.
  This is offline source/render equivalence, not live decryption, schema,
  admission, Helm chart rendering, or cluster-health verification.
- `git diff --check` and Actionlint 1.7.7 pass. The one-time comparison also
  passed with PyYAML 6.0.2. All HelmRelease source files and Flux Kustomization
  resource files remain byte-identical.
- The replacement recursive Flux CLI command emits the same **291 resources**
  as the original per-path comparison: no additions, omissions, or modifications.
  AgentGateway and Redis also build with the Kustomize CLI.

| Count | Before (`7300c67`) | After |
| --- | ---: | ---: |
| Repository files (tracked source, including archives/docs/CI) | 395 | 386 |
| YAML files (`.yaml` / `.yml`, including archives/CI) | 389 | 380 |
| Kustomize configuration files | 62 | 55 |
| Active Flux paths | 47 | 47 |
| ExternalSecret patch files | 20 | 0 |

The manifest-only change removes ten files net. One CI workflow is added,
yielding nine fewer repository files overall. Readability and unchanged behavior,
not YAML line count, drive the change.

The prior repository had **no CI workflow**: validation was a README loop that
only found Kustomizations and echoed failures without failing the shell.
`.github/workflows/validate.yaml` now installs Flux and Kustomize through setup
actions, then runs Flux's recursive offline build with a local source mapping.
AgentGateway and Redis, outside the root reconciliation graph, have two explicit
Kustomize build commands. No custom Python, PyYAML dependency, or validator tests
remain. Argo-managed workloads are intentionally skipped in ongoing CI because
Argo is being retired; their existing manifests remain unchanged.

This is render validation, not ongoing before/after equivalence, cross-path
ownership, decryption, or live-schema validation. See the README for the exact
CLI commands. Keep any saved render output outside the repository so it cannot
be discovered as input.

Reference: [Flux automatic Kustomization generation](https://fluxcd.io/flux/components/kustomize/kustomizations/#generating-a-kustomizationyaml-file).
