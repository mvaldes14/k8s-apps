#!/usr/bin/env python3
"""Offline Flux builds, duplicate checks, and optional exact semantic comparison.

Requires flux, kustomize, and PyYAML. Never contacts the Kubernetes API.
Remote Kustomize resources still require network access.
"""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

import yaml

FLUX_API = "kustomize.toolkit.fluxcd.io/"
ROOT = "overlays/fluxcd/root-kustomization.yaml"


def documents(text):
    return [doc for doc in yaml.safe_load_all(text) if doc is not None]


def identity(doc):
    if not isinstance(doc, dict):
        raise ValueError("rendered document is not a Kubernetes object")
    metadata = doc.get("metadata", {})
    if not all((doc.get("apiVersion"), doc.get("kind"), metadata.get("name"))):
        raise ValueError("rendered object lacks apiVersion, kind, or metadata.name")
    # API versions of the same group/kind are the same Kubernetes identity.
    group = doc["apiVersion"].split("/")[0] if "/" in doc["apiVersion"] else ""
    return "/".join((group, doc["kind"], metadata.get("namespace", ""), metadata["name"]))


def normalize(docs):
    objects = {}
    for doc in docs:
        key = identity(doc)
        if key in objects:
            raise ValueError(f"duplicate resource: {key}")
        objects[key] = doc
    return objects


def run(args, cwd):
    result = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=180)
    if result.returncode:
        raise RuntimeError(f"{' '.join(args)}\n{result.stderr}")
    return result.stdout


def local_path(repo, value):
    path = (repo / value).resolve()
    if not path.is_relative_to(repo) or not path.is_dir():
        raise ValueError(f"invalid local reconciliation path: {value}")
    return path


def flux_build(repo, obj):
    spec = obj["spec"]
    # dry-run skips substituteFrom; never silently claim complete verification.
    if spec.get("postBuild", {}).get("substituteFrom"):
        raise ValueError(f"cluster-dependent substitutions unsupported: {identity(obj)}")
    if spec.get("decryption"):
        print(f"NOTE: {obj['metadata']['name']}: comparing encrypted manifests; no SOPS decryption in dry-run")
    path = local_path(repo, spec.get("path", "."))
    with tempfile.TemporaryDirectory(prefix="flux-validation-") as tmp:
        manifest = Path(tmp) / "kustomization.yaml"
        manifest.write_text(yaml.safe_dump(obj))
        return run([
            "flux", "build", "kustomization", obj["metadata"]["name"],
            "--namespace", obj["metadata"].get("namespace", "flux-system"),
            "--path", str(path), "--kustomization-file", str(manifest),
            "--dry-run", "--in-memory-build",
        ], repo)


def capture(repo, output):
    output.mkdir(parents=True, exist_ok=True)
    root = documents((repo / ROOT).read_text())[0]
    queue = [root]
    seen = set()
    paths = set()
    snapshots = {}
    owners = {}
    sources = {}
    while queue:
        obj = queue.pop(0)
        key = identity(obj)
        if key in seen:
            continue
        seen.add(key)
        spec = obj["spec"]
        if spec.get("suspend"):
            raise ValueError(f"suspended reconciliation needs explicit review: {key}")
        source = spec["sourceRef"]
        source_id = (source["kind"], source.get("namespace", obj["metadata"].get("namespace", "flux-system")), source["name"])
        if obj != root and sources.get(source_id) not in (
            "https://github.com/mvaldes14/k8s-apps", "https://github.com/mvaldes14/k8s-apps.git",
        ):
            raise ValueError(f"unmapped source for {key}: {source_id}")
        path = str(local_path(repo, spec.get("path", ".")).relative_to(repo))
        raw = flux_build(repo, obj)
        docs = documents(raw)
        objects = normalize(docs)
        snapshots[f"flux:{key}"] = {"path": path, "objects": objects}
        paths.add(path)
        (output / (obj["metadata"]["name"] + ".yaml")).write_text(raw)
        for resource_key in objects:
            owners.setdefault(resource_key, []).append(key)
        for resource in docs:
            if resource.get("kind") == "GitRepository":
                source_spec = resource["spec"]
                if source_spec.get("ignore") or source_spec.get("include") or source_spec.get("sparseCheckout"):
                    raise ValueError("source filtering needs artifact-aware validation")
                sources[("GitRepository", resource["metadata"].get("namespace", ""), resource["metadata"]["name"])] = source_spec["url"]
            if resource.get("kind") == "Kustomization" and resource.get("apiVersion", "").startswith(FLUX_API):
                queue.append(resource)

    # Also cover Argo-managed workloads, manual apps, and local child builds.
    # These are NOT additional Flux reconciliation boundaries.
    for filename in sorted((repo / "overlays").rglob("kustomization.yaml")):
        path = str(filename.parent.relative_to(repo))
        if path not in paths:
            raw = run(["kustomize", "build", str(filename.parent)], repo)
            snapshots[f"supplemental:{path}"] = {"path": path, "objects": normalize(documents(raw))}
            (output / (path.replace("/", "__") + ".yaml")).write_text(raw)
    duplicates = {key: value for key, value in owners.items() if len(value) > 1}
    result = {"builds": snapshots, "shared_ownership": duplicates}
    (output / "snapshot.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    flux_count = sum(key.startswith("flux:") for key in snapshots)
    if duplicates:
        raise ValueError(f"shared resource ownership across Flux paths: {duplicates}")
    print(f"PASS: {flux_count} Flux paths; {len(snapshots) - flux_count} supplemental builds")
    print(f"Resources across Flux paths: {sum(len(v['objects']) for k, v in snapshots.items() if k.startswith('flux:'))}")
    return result


def compare(before, after):
    problems = []
    for key in sorted(before["builds"].keys() | after["builds"].keys()):
        old = before["builds"].get(key)
        new = after["builds"].get(key)
        if old is None or new is None:
            problems.append(f"build added/removed: {key}")
            continue
        if old["path"] != new["path"]:
            problems.append(f"reconciliation path changed: {key}")
        a, b = old["objects"], new["objects"]
        for resource in sorted(a.keys() | b.keys()):
            if resource not in a:
                problems.append(f"{key}: added {resource}")
            elif resource not in b:
                problems.append(f"{key}: missing {resource}")
            elif json.dumps(a[resource], sort_keys=True) != json.dumps(b[resource], sort_keys=True):
                problems.append(f"{key}: modified {resource}")
    if before["shared_ownership"] != after["shared_ownership"]:
        problems.append("cross-reconciliation ownership changed")
    if problems:
        raise ValueError("\n".join(problems))
    print("PASS: normalized resources identical; no missing, added, duplicated, or modified resources")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output", type=Path, required=True, help="snapshot directory outside repository")
    parser.add_argument("--compare", type=Path, help="previous snapshot directory")
    args = parser.parse_args()
    repo = args.repo.resolve()
    output = args.output.resolve()
    if output.is_relative_to(repo):
        parser.error("output must be outside repository (avoid automatic discovery)")
    if args.compare and output == args.compare.resolve():
        parser.error("output must not overwrite the comparison baseline")
    try:
        result = capture(repo, output)
        if args.compare:
            compare(json.loads((args.compare / "snapshot.json").read_text()), result)
    except (ValueError, RuntimeError, subprocess.TimeoutExpired, OSError, yaml.YAMLError) as error:
        parser.exit(1, f"FAIL: {error}\n")


if __name__ == "__main__":
    main()
