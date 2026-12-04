"""Unit and offline Flux CLI regression tests for manifest validation."""
import copy
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import yaml

spec = importlib.util.spec_from_file_location("validate", Path(__file__).with_name("validate-manifests.py"))
validate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validate)


def resource(name="example"):
    return {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": name, "namespace": "default"}, "data": {"value": "unchanged"}}


def snapshot(objects):
    return {"builds": {"flux:test": {"path": "app", "objects": validate.normalize(objects)}}, "shared_ownership": {}}


class ComparisonTests(unittest.TestCase):
    def test_document_order_ignored(self):
        validate.compare(snapshot([resource("a"), resource("b")]), snapshot([resource("b"), resource("a")]))

    def test_duplicate_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate resource"):
            validate.normalize([resource(), resource()])

    def test_duplicate_across_api_versions_rejected(self):
        first, second = resource(), resource()
        first["apiVersion"], second["apiVersion"] = "example.com/v1", "example.com/v2"
        with self.assertRaisesRegex(ValueError, "duplicate resource"):
            validate.normalize([first, second])

    def test_non_manifest_rejected(self):
        for doc in ([{"op": "replace"}], {"replicas": 1}, {"kind": "ConfigMap"}):
            with self.subTest(doc=doc), self.assertRaises(ValueError):
                validate.normalize([doc])

    def test_added_missing_modified_detected(self):
        original = snapshot([resource()])
        for field, value in (("apiVersion", "v2"), ("data", {"value": "changed"}), ("metadata", {"name": "new", "namespace": "other"})):
            changed = resource()
            changed[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate.compare(original, snapshot([changed]))
        for changed in ([], [resource(), resource("extra")]):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                validate.compare(original, snapshot(changed))

    def test_scalar_types_preserved(self):
        a, b = resource(), resource()
        a["spec"], b["spec"] = {"value": 1}, {"value": True}
        with self.assertRaisesRegex(ValueError, "modified"):
            validate.compare(snapshot([a]), snapshot([b]))

    def test_output_cannot_overwrite_baseline(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch("sys.argv", ["validate", "--repo", tmp, "--output", tmp + "-baseline", "--compare", tmp + "-baseline"]):
                with self.assertRaises(SystemExit) as error:
                    validate.main()
                self.assertEqual(error.exception.code, 2)

    def test_list_order_preserved(self):
        a, b = resource(), resource()
        a["spec"], b["spec"] = {"items": ["a", "b"]}, {"items": ["b", "a"]}
        with self.assertRaisesRegex(ValueError, "modified"):
            validate.compare(snapshot([a]), snapshot([b]))

    def test_boundary_changes_detected(self):
        before = snapshot([resource()])
        after = copy.deepcopy(before)
        after["builds"]["flux:test"]["path"] = "other"
        with self.assertRaisesRegex(ValueError, "path changed"):
            validate.compare(before, after)
        after = copy.deepcopy(before)
        after["builds"].pop("flux:test")
        with self.assertRaisesRegex(ValueError, "build added/removed"):
            validate.compare(before, after)

    def test_outside_repo_path_rejected(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ValueError):
            validate.local_path(Path(tmp), "..")


class FluxDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        self.path = self.repo / "manifests"
        self.path.mkdir()
        self.obj = {
            "apiVersion": "kustomize.toolkit.fluxcd.io/v1", "kind": "Kustomization",
            "metadata": {"name": "test", "namespace": "flux-system"},
            "spec": {"path": "./manifests", "interval": "1m", "prune": True,
                     "sourceRef": {"kind": "GitRepository", "name": "test"}},
        }

    def test_plain_directory_and_nested_selective_kustomization(self):
        (self.path / "plain.yaml").write_text(yaml.safe_dump(resource("plain")))
        nested = self.path / "nested"
        nested.mkdir()
        (nested / "selected.yaml").write_text(yaml.safe_dump(resource("selected")))
        (nested / "values.yaml").write_text("not-a-manifest: true\n")
        (nested / "kustomization.yaml").write_text("apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\nnamespace: nested\nresources:\n  - selected.yaml\n")
        docs = validate.documents(validate.flux_build(self.repo, self.obj))
        self.assertEqual({d["metadata"]["name"] for d in docs}, {"plain", "selected"})
        selected = next(d for d in docs if d["metadata"]["name"] == "selected")
        self.assertEqual(selected["metadata"]["namespace"], "nested")
        self.assertFalse((self.path / "kustomization.yaml").exists(), "in-memory build must not mutate checkout")

    def test_unrelated_yaml_in_plain_directory_fails(self):
        (self.path / "plain.yaml").write_text(yaml.safe_dump(resource()))
        (self.path / "values.yaml").write_text("not-a-manifest: true\n")
        with self.assertRaises(RuntimeError):
            validate.flux_build(self.repo, self.obj)

    def test_cluster_substitutions_fail_closed(self):
        self.obj["spec"]["postBuild"] = {"substituteFrom": [{"kind": "Secret", "name": "cluster-only"}]}
        with self.assertRaisesRegex(ValueError, "substitutions unsupported"):
            validate.flux_build(self.repo, self.obj)


if __name__ == "__main__":
    unittest.main()
