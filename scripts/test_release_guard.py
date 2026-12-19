import contextlib
import io
import json
import tempfile
import unittest
import zipfile
from unittest.mock import patch
from pathlib import Path

from release_guard import TARGETS, readback, source_version, verify, visible


class ReleaseTests(unittest.TestCase):
    def test_tag_before_bump(self):
        with self.assertRaisesRegex(ValueError, "Tag"):
            source_version("v0.1.1")

    def test_source_mismatch(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "crates/sidecar-proxy").mkdir(parents=True)
            version = json.loads(Path("package.json").read_text())["version"]
            files = ["package.json", "crates/sidecar-proxy/Cargo.toml", "Cargo.lock", "CHANGELOG.md"]
            for name in files:
                (root / name).write_bytes(Path(name).read_bytes())
            tag = f"v{version}"
            self.assertEqual(source_version(tag, root), version)
            for name, error in zip(files[1:], ["Cargo version", "Cargo.lock", "changelog"]):
                with self.subTest(name=name):
                    path = root / name
                    original = path.read_text()
                    path.write_text(original.replace(version, "99.99.99"))
                    with self.assertRaisesRegex(ValueError, error):
                        source_version(tag, root)
                    path.write_text(original)

    def fixture(self, target, package="0.1.2", manifest="0.1.2", library=True, executable=True, prerelease=False):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "test.vsix"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("extension/package.json", json.dumps(dict(
                publisher="jo-hemphill", name="llm-sidecar", version=package)))
            channel = '<Property Id="Microsoft.VisualStudio.Code.PreRelease" Value="true"/>' if prerelease else ""
            archive.writestr("extension.vsixmanifest",
                             f'<Package><Identity Id="llm-sidecar" Publisher="jo-hemphill" '
                             f'Version="{manifest}" TargetPlatform="{target}"/>{channel}</Package>')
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

    def test_reject_unexpected_contents(self):
        with self.assertRaisesRegex(ValueError, "stable"):
            verify(self.fixture("linux-x64", prerelease=True), "linux-x64", "0.1.2")
        path = self.fixture("linux-x64")
        with zipfile.ZipFile(path, "a") as archive:
            archive.writestr("extension/bin/darwin-x64/sidecar-proxy", "other")
        with self.assertRaisesRegex(ValueError, "Unexpected binary"):
            verify(path, "linux-x64", "0.1.2")

    @patch("release_guard.urllib.request.urlopen")
    def test_marketplace_channel(self, request):
        item = dict(version="0.1.2", targetPlatform="linux-x64")
        extension = dict(extensionName="llm-sidecar", publisher=dict(publisherName="jo-hemphill"),
                         versions=[item])
        for properties, expected in [
            (None, False), ([], True),
            ([dict(key="Microsoft.VisualStudio.Code.PreRelease", value="true")], False),
        ]:
            with self.subTest(properties=properties):
                item["properties"] = properties
                data = {"results": [{"extensions": [extension]}]}
                request.return_value = io.StringIO(json.dumps(data))
                self.assertEqual(visible("marketplace", "linux-x64", "0.1.2"), expected)
                self.assertEqual(json.loads(request.call_args.args[0].data)["flags"], 17)

    @patch("release_guard.urllib.request.urlopen")
    def test_open_vsx_channel(self, request):
        stable = dict(version="0.1.2", targetPlatform="linux-x64", preRelease=False, downloadable=True)
        for changes in ({}, dict(preRelease=True), dict(downloadable=False),
                        dict(targetPlatform="darwin-x64"), dict(version="0.1.0")):
            with self.subTest(changes=changes):
                request.return_value = io.StringIO(json.dumps(stable | changes))
                self.assertEqual(visible("open-vsx", "linux-x64", "0.1.2"), not changes)

    def test_all_visible(self):
        for registry in ("marketplace", "open-vsx"):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                readback(registry, "0.1.2", TARGETS, lambda *_: True, self.fail)
            self.assertEqual(output.getvalue().splitlines(),
                             [f"{registry} 0.1.2 {t} 1 visible" for t in sorted(TARGETS)])
            print(output.getvalue())

    def test_partial_release(self):
        calls = []
        def lookup(registry, target, version):
            calls.append(target)
            return target != "linux-x64" or calls.count(target) == 2

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            readback("marketplace", "0.1.2", TARGETS, lookup, lambda _: None)
        lines = output.getvalue().splitlines()
        self.assertIn("marketplace 0.1.2 linux-x64 1 missing", lines)
        self.assertEqual(lines[-1], "marketplace 0.1.2 linux-x64 2 visible")
        self.assertEqual(sum(line.endswith(" visible") for line in lines), len(TARGETS))
        print(output.getvalue())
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
