import contextlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from release_guard import TARGETS, readback, source_version, verify


class ReleaseTests(unittest.TestCase):
    def test_tag_before_bump(self):
        with self.assertRaisesRegex(ValueError, "Tag"):
            source_version("v0.1.1")

    def fixture(self, target, package="0.1.2", manifest="0.1.2", library=True, executable=True):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "test.vsix"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("extension/package.json", json.dumps(dict(
                publisher="jo-hemphill", name="llm-sidecar", version=package)))
            archive.writestr("extension.vsixmanifest",
                             f'<Package><Identity Id="llm-sidecar" Publisher="jo-hemphill" '
                             f'Version="{manifest}" TargetPlatform="{target}"/></Package>')
            archive.writestr("extension/dist/extension.js", "js")
            for binary in ("sidecar-proxy", "llama-server"):
                suffix = ".exe" if target == "win32-x64" else ""
                entry = zipfile.ZipInfo(f"extension/bin/{target}/{binary}{suffix}")
                entry.external_attr = (0o755 if executable else 0o644) << 16
                archive.writestr(entry, "exe")
            if library:
                ext = {"linux": "so.0", "win32": "dll", "darwin": "dylib"}[target.split("-")[0]]
                archive.writestr(f"extension/bin/{target}/ggml.{ext}", "lib")
        return path

    def test_platforms(self):
        for target in TARGETS:
            with self.subTest(target=target):
                verify(self.fixture(target), target, "0.1.2")
                with self.assertRaisesRegex(ValueError, "embedded"):
                    verify(self.fixture(target, "0.1.0", "0.1.0"), target, "0.1.1")
                with self.assertRaisesRegex(ValueError, "Version"):
                    verify(self.fixture(target, manifest="0.1.0"), target, "0.1.2")
                with self.assertRaisesRegex(ValueError, "ggml"):
                    verify(self.fixture(target, library=False), target, "0.1.2")
        with self.assertRaisesRegex(ValueError, "Non-executable"):
            verify(self.fixture("linux-x64", executable=False), "linux-x64", "0.1.2")
        with self.assertRaisesRegex(ValueError, "TargetPlatform"):
            verify(self.fixture("linux-x64"), "win32-x64", "0.1.2")

    def test_partial_release(self):
        calls = []
        def lookup(registry, target, version):
            calls.append(target)
            return target != "linux-x64" or calls.count(target) == 2

        readback("marketplace", "0.1.2", TARGETS, lookup, lambda _: None)
        self.assertEqual(sorted(calls), sorted([*TARGETS, "linux-x64"]))

    def test_timeout(self):
        waits = []
        def lookup(registry, target, version):
            if target == "win32-x64":
                raise OSError("SECRET_CANARY")
            return target != "darwin-arm64"

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            with self.assertRaisesRegex(RuntimeError, "timeout.*darwin-arm64, win32-x64"):
                readback("open-vsx", "0.1.2", TARGETS, lookup, waits.append)
        self.assertNotIn("SECRET_CANARY", output.getvalue())
        self.assertEqual(waits, [20] * 5)
        print(output.getvalue())
