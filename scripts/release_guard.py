"""Verify Sidecar release inputs, VSIX identity and public registry visibility."""
import argparse
import hashlib
import json
import re
import time
import tomllib
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

TARGETS = ("linux-x64", "win32-x64", "darwin-x64", "darwin-arm64")
PUBLISHER = "jo-hemphill"
NAME = "llm-sidecar"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def source_version(tag, root=Path(".")):
    pkg = json.loads((root / "package.json").read_text())
    version = pkg["version"]
    require(re.fullmatch(r"\d+\.\d+\.\d+", version) and tag == f"v{version}",
            f"Tag {tag} disagrees with stable package version {version}")
    require((pkg["publisher"], pkg["name"]) == (PUBLISHER, NAME), "Wrong extension ID")
    cargo = tomllib.loads((root / "crates/sidecar-proxy/Cargo.toml").read_text())
    require(cargo["package"]["version"] == version, "Wrong Cargo version")
    lock = tomllib.loads((root / "Cargo.lock").read_text())
    versions = [pkg["version"] for pkg in lock["package"]
                if pkg["name"] == "sidecar-proxy" and "source" not in pkg]
    require(versions == [version], "Wrong Cargo.lock version")
    notes = (root / "CHANGELOG.md").read_text().splitlines()
    require(next((line for line in notes if line.startswith("## ")), None) == f"## {version}",
            "Wrong changelog heading")
    return version


def check_archive(archive):
    names = archive.namelist()
    require(len(names) == len(set(names)) and archive.testzip() is None, "Invalid archive")


def verify(path, target, version):
    with zipfile.ZipFile(path) as archive:
        check_archive(archive)
        pkg = json.loads(archive.read("extension/package.json"))
        require((pkg["publisher"], pkg["name"], pkg["version"]) == (PUBLISHER, NAME, version),
                "Wrong embedded package")
        manifest = ET.fromstring(archive.read("extension.vsixmanifest"))
        identity, = manifest.findall(".//{*}Identity")
        expected = dict(Publisher=PUBLISHER, Id=NAME, Version=version, TargetPlatform=target)
        for key, value in expected.items():
            require(identity.get(key) == value, f"Wrong VSIX {key}")
        require(not any(p.get("Id") == "Microsoft.VisualStudio.Code.PreRelease"
                        for p in manifest.findall(".//{*}Property")), "Expected stable VSIX")
        require(archive.getinfo("extension/dist/extension.js").file_size, "Empty extension")
        runtime(archive, target, "extension/")
    print(target, version, hashlib.sha256(path.read_bytes()).hexdigest())


def runtime(archive, target, root):
    names = archive.namelist()
    prefix = f"{root}bin/{target}/"
    suffix = ".exe" if target.startswith("win32") else ""
    for name in ("sidecar-proxy", "llama-server"):
        entry = archive.getinfo(prefix + name + suffix)
        require(entry.file_size, f"Empty {name}")
        if not suffix:
            require(entry.external_attr >> 16 & 0o100, f"Non-executable {name}")
    require(any(n.startswith(prefix) and "ggml" in n and
                re.search(r"\.(dll|dylib|so(\.\d+)*)$", n) and archive.getinfo(n).file_size
                for n in names), "Missing ggml library")
    require(all(n.startswith(prefix) for n in names if n.startswith(f"{root}bin/")
                and not n.endswith(("/", ".gitkeep"))), "Unexpected binary directory")


def visible(registry, target, version):
    if registry == "open-vsx":
        url = f"https://open-vsx.org/api/{PUBLISHER}/{NAME}/{target}/{version}"
        try:
            with urllib.request.urlopen(url, timeout=10) as response:
                data = json.load(response)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return False
            raise
        return (data.get("version") == version and data.get("targetPlatform") == target
                and not data.get("preRelease") and data.get("downloadable") is True)
    query = {"filters": [{"criteria": [{"filterType": 7, "value": f"{PUBLISHER}.{NAME}"}]}],
             "flags": 1 | 16}  # Include versions and version properties
    request = urllib.request.Request(
        "https://marketplace.visualstudio.com/_apis/public/gallery/extensionquery",
        json.dumps(query).encode(), {"Content-Type": "application/json",
                                    "Accept": "application/json;api-version=7.1-preview.1"})
    with urllib.request.urlopen(request, timeout=10) as response:
        extensions = json.load(response)["results"][0]["extensions"]
    for extension in extensions:
        if (extension["extensionName"] != NAME or
                extension["publisher"]["publisherName"] != PUBLISHER):
            continue
        for item in extension["versions"]:
            if item["version"] != version or item.get("targetPlatform") != target:
                continue
            properties = item.get("properties")
            if isinstance(properties, list) and not any(
                prop["key"] == "Microsoft.VisualStudio.Code.PreRelease"
                and str(prop["value"]).lower() != "false" for prop in properties
            ):
                return True
    return False


def readback(registry, version, targets, lookup=visible, sleep=time.sleep):
    missing = set(targets)
    for attempt in range(1, 7):
        for target in sorted(missing):
            try:
                found = lookup(registry, target, version)
                status = "visible" if found else "missing"
                if found:
                    missing.remove(target)
            except (OSError, ValueError, KeyError, IndexError, TypeError):
                status = "query failed"
            print(registry, version, target, attempt, status)
        if not missing:
            return
        if attempt < 6:
            sleep(20)
    raise RuntimeError(f"{registry} {version} timeout. Check these targets before retrying: "
                       + ", ".join(sorted(missing)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("tag")
    parser.add_argument("--target", choices=TARGETS)
    parser.add_argument("--offline", type=Path)
    parser.add_argument("--vsix", type=Path)
    parser.add_argument("--registry", choices=("marketplace", "open-vsx"))
    args = parser.parse_args()
    version = source_version(args.tag)
    if args.vsix:
        require(args.target, "Specify --target for VSIX verification")
        verify(args.vsix, args.target, version)
    if args.offline:
        require(args.target, "Specify --target for offline verification")
        with zipfile.ZipFile(args.offline) as archive:
            check_archive(archive)
            runtime(archive, args.target, "")
    if args.registry:
        readback(args.registry, version, [args.target] if args.target else TARGETS)
