# Publishing

## Architecture: what ships where

LLM Sidecar uses **bind-and-return** tool orchestration: the upstream reasoning model never receives structured tool calls; the local bind model synthesizes them and Copilot executes tools with Human-in-the-Loop approval. Any request with tools uses this path regardless of endpoint adapter.

| Asset | In VSIX (Marketplace / Open VSX / GitHub Release) | Post-install download |
|-------|---------------------------------------------------|------------------------|
| Extension JS (`dist/extension.js`) | Yes | — |
| `assets/runtime-manifest.json` | Yes | — |
| `sidecar-proxy` (per-platform VSIX under `bin/<platform>/`) | Yes | — |
| Minimal `llama-server` runtime (server + shared libs for that platform) | Yes (per-platform VSIX) | **LLM Sidecar: Download Llama Server** or `pnpm run fetch:llama-server` (dev / refresh) |
| Bind-model GGUF | No | **LLM Sidecar: Download Bind Model** or `pnpm run fetch:model` |
| Offline bundle zip | GitHub Release only | Air-gapped installs |

Manifest pin: `assets/runtime-manifest.json` (llama.cpp tag + US-compliant bind-model catalog).

## Supported platforms

Each release ships **one VSIX per platform**:

- `linux-x64`
- `win32-x64`
- `darwin-x64`
- `darwin-arm64`

Other VS Code targets (e.g. `linux-arm64`, `win32-arm64`) are unsupported. The extension is bundle-only for the proxy (no runtime download fallback); users on unsupported platforms see “no compatible version.”

## Expected VSIX layout

After `vsce package --target <platform>`, each VSIX should contain **only that platform’s** binaries:

```
extension/
  dist/extension.js
  assets/runtime-manifest.json
  bin/linux-x64/sidecar-proxy          # example: linux-x64 VSIX only
  bin/linux-x64/llama-server
  bin/linux-x64/libggml*.so            # shared libs required at runtime
  package.json
  README.md
  LICENSE
  CHANGELOG.md
```

The minimal llama runtime includes `llama-server` (or `llama-server.exe`) plus **all** shared libraries (`*.dll`, `*.so*`, `*.dylib`). Extra llama.cpp executables (`llama-cli`, `llama-bench`, etc.) are not bundled.

## Build a local VSIX

Start in a clean checkout on Linux x64 with Node.js 26, npm, pnpm 11.6.0, stable Rust, Python 3.11+ and tar on your PATH. This example packages the bundled CPU runtime without downloading a GGUF model.

```bash
pnpm install --frozen-lockfile
pnpm run build
node scripts/fetch-llama-server.mjs --variant cpu --platform linux-x64
node scripts/create-vsix.mjs --target linux-x64
python3 scripts/release_guard.py v0.1.2 --target linux-x64 --vsix llm-sidecar-linux-x64.vsix
```

The guard prints the platform, version and SHA-256 digest on success. To build on another supported host, substitute its platform ID throughout and use the archive tools for that OS. The build compiles for the host. Changing the VSIX target alone does not cross-compile the proxy.

Only CI uses `layout-release-binaries.mjs` to stage downloaded build artifacts. Release VSIXes are built by [.github/workflows/release.yml](../.github/workflows/release.yml) on `v*` tags (matrix over all four platforms).

## Install links

| Registry | URL |
|----------|-----|
| Visual Studio Marketplace | https://marketplace.visualstudio.com/items?itemName=jo-hemphill.llm-sidecar |
| Open VSX (VSCodium, etc.) | https://open-vsx.org/extension/jo-hemphill/llm-sidecar |
| GitHub Releases | https://github.com/josh-hemphill/vscode-llm-sidecar/releases |

## Marketplace publishing (maintainers)

### Prerequisites

- Publisher **`jo-hemphill`** on [Visual Studio Marketplace](https://marketplace.visualstudio.com/)
- Namespace **`jo-hemphill`** on [Open VSX](https://open-vsx.org/) (separate onboarding from VS Marketplace)
- GitHub Environment **`marketplace`** with secrets:
  - `VSCE_PAT` — Personal Access Token for Visual Studio Marketplace publish
  - `OVSX_PAT` — Open VSX access token

### CI trigger

**The 0.1.2 correction is already versioned.** Skip the bump for this release. Running it again would prepare 0.1.3. Leave v0.1.1 intact even though its packages contained 0.1.0.

For future patches, run `pnpm run bump:patch --message "Short release note"` and `cargo check -p sidecar-proxy` once. Review and commit both manifests, the lockfile and the changelog together. Replace v0.1.2 in the examples with the intended tag. The bump script rejects `--tag` because tagging before commit points at the previous revision.

After the Council gate, merge and verify green CI on the exact release commit. Check out that commit and run the following before separately authorizing a tag push.

```bash
python3 scripts/release_guard.py v0.1.2
python3 -B -m unittest discover -s scripts
```

Push only the approved tag. The release workflow verifies four stable packages before creating the GitHub release. The `publish-marketplace` and `publish-open-vsx` jobs each run once per platform. Both use the existing `marketplace` environment. Each job installs only its own CLI and references only its own token. Each job checks public visibility up to six times.

### Partial publication

Run both checks from the tagged checkout to list missing targets.

```bash
python3 scripts/release_guard.py v0.1.2 --registry marketplace
python3 scripts/release_guard.py v0.1.2 --registry open-vsx
```

On timeout, distinguish query failures from absent listings. Check the publisher dashboard and wait for indexing before retrying. Compare the GitHub release SHA-256 with the packaging job and verify the downloaded VSIX with `--target linux-x64 --vsix llm-sidecar-linux-x64.vsix` (substitute the affected platform). Rerun only the failed matrix job for a confirmed missing target using the original artifact. Never rerun a successful upload to resolve a readback failure. Recheck both registries and smoke-install each target. If an incorrect version is already public, prepare a new patch.

## Release assets (GitHub)

| Asset | Delivery |
|-------|----------|
| `llm-sidecar-<platform>.vsix` (four platforms) | GitHub Release + both marketplaces |
| `llm-sidecar-offline-<platform>-slim.zip` | GitHub Release only |

## Air-gapped installs

**Slim offline bundle** (CI artifact):

1. Extract `llm-sidecar-offline-<platform>-slim.zip`
2. Install the matching platform VSIX from the GitHub Release, Marketplace, or Open VSX
3. Copy `bin/` into the extension directory or set `llmSidecar.orchestrator.llamaServerBinaryPath`
4. Run `node scripts/fetch-model.mjs --id default` with `HF_TOKEN` or pre-seed `.assets/models/` and set `llmSidecar.orchestrator.modelPath`

The offline bundle includes the same minimal llama-server runtime (server + shared libs) as the VSIX, not just the executable.

**Full tier** (`pnpm run package:offline -- --tier full` locally) includes the default GGUF when present in `.assets/models/`.

## Corporate model mirror

Set `llmSidecar.orchestrator.modelMirrorUrl` to an internal HTTPS URL serving the same GGUF artifact. Mirror URL is tried before HuggingFace sources in the manifest.

## Contributor setup

See [CONTRIBUTING.md](CONTRIBUTING.md) for `pnpm run setup:dev` and asset verification.
