"""Exercise packaging after the 0644 artifact download used in CI."""
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from release_guard import TARGETS, runtime


class OfflineTests(unittest.TestCase):
    def test_downloaded_artifacts(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            shutil.copytree("scripts", root / "scripts")
            shutil.copytree("assets", root / "assets")

            def node(*args):
                return subprocess.run(["node", *args], cwd=root, check=True,
                                      stdout=subprocess.PIPE, text=True).stdout

            for target in TARGETS:
                with self.subTest(target=target):
                    artifacts = root / "artifacts" / target
                    artifacts.mkdir(parents=True)
                    suffix = ".exe" if target.startswith("win32") else ""
                    ext = {"linux": "so", "win32": "dll", "darwin": "dylib"}[target.split("-")[0]]
                    for name in ("sidecar-proxy" + suffix, "llama-server" + suffix, "ggml." + ext):
                        path = artifacts / name
                        path.write_text(target)
                        path.chmod(0o644)
                    node("scripts/layout-release-binaries.mjs", artifacts, "--platform", target)
                    node("scripts/package-offline-bundle.mjs", "--platform", target)
                    archive = root / "artifacts/offline" / f"llm-sidecar-offline-{target}-slim.zip"
                    extracted = root / "extracted" / target
                    with zipfile.ZipFile(archive) as bundle:
                        runtime(bundle, target, "")
                        bundle.extractall(extracted)
                    self.assertIn("(default)", node(extracted / "scripts/fetch-model.mjs", "--list"))
            self.assertEqual(len(list((root / "artifacts/offline").glob("*.zip"))), len(TARGETS))
