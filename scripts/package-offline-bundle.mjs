#!/usr/bin/env node
import { cpSync, existsSync, mkdirSync, readdirSync, statSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { execFileSync } from "node:child_process";
import {
  getModelEntry,
  loadManifest,
  platformArchDir,
} from "./asset-lib.mjs";
import { keepLlamaRuntimeFile } from "./llama-runtime-files.mjs";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const args = process.argv.slice(2);
const getFlag = (name) => {
  const idx = args.indexOf(name);
  return idx >= 0 ? args[idx + 1] : undefined;
};

const tier = getFlag("--tier") ?? "slim";
const modelId = getFlag("--model-id") ?? "default";
const outDir = resolve(getFlag("--out") ?? join(root, "artifacts", "offline"));
const manifest = loadManifest();
const platform = getFlag("--platform") ?? platformArchDir();
if (!Object.hasOwn(manifest.llamaServer.platforms, platform) || !["slim", "full"].includes(tier)) {
  throw new Error("Unsupported platform or tier");
}

mkdirSync(outDir, { recursive: true });
const bundleDir = join(outDir, `llm-sidecar-offline-${platform}-${tier}`);
mkdirSync(bundleDir, { recursive: true });

const binDest = join(bundleDir, "bin", platform);
mkdirSync(binDest, { recursive: true });

const proxyName =
  platform.startsWith("win32-") ? "sidecar-proxy.exe" : "sidecar-proxy";
const proxySrc = join(root, "bin", platform, proxyName);
const binSrc = join(root, "bin", platform);

cpSync(proxySrc, join(binDest, proxyName));
for (const name of readdirSync(binSrc)) {
  const src = join(binSrc, name);
  if (statSync(src).isFile() && keepLlamaRuntimeFile(name, platform)) {
    cpSync(src, join(binDest, name));
  }
}

mkdirSync(join(bundleDir, "assets"), { recursive: true });
mkdirSync(join(bundleDir, "scripts"), { recursive: true });
cpSync(join(root, "assets", "runtime-manifest.json"), join(bundleDir, "assets", "runtime-manifest.json"));
for (const file of ["fetch-model.mjs", "asset-lib.mjs", "llama-runtime-files.mjs"]) {
  cpSync(join(root, "scripts", file), join(bundleDir, "scripts", file));
}

const entry = getModelEntry(manifest, modelId);
if (tier === "full" && entry) {
  const modelSrc = join(root, ".assets", "models", entry.filename);
  if (existsSync(modelSrc)) {
    mkdirSync(join(bundleDir, "models"), { recursive: true });
    cpSync(modelSrc, join(bundleDir, "models", entry.filename));
  }
}

writeFileSync(
  join(bundleDir, "README.txt"),
  [
    "LLM Sidecar offline bundle",
    `Platform: ${platform}`,
    `Tier: ${tier}`,
    "",
    "Install the VSIX separately, then copy bin/ into the extension directory",
    "or set llmSidecar.orchestrator.llamaServerBinaryPath.",
    tier === "slim"
      ? "Run scripts/fetch-model.mjs with Node to download the default GGUF."
      : "Default model included in models/ when tier=full.",
    "",
    "Set HF_TOKEN for gated HuggingFace downloads.",
  ].join("\n")
);

const zipName = join(outDir, `llm-sidecar-offline-${platform}-${tier}.zip`);
if (process.platform === "win32") {
  execFileSync("powershell", ["-NoProfile", "-Command", `Compress-Archive -Path '${bundleDir.replace(/'/g, "''")}\\*' -DestinationPath '${zipName.replace(/'/g, "''")}' -Force`],
    { stdio: "inherit" }
  );
} else {
  execFileSync("zip", ["-r", zipName, "."], { cwd: bundleDir, stdio: "inherit" });
}

console.log(`Offline bundle: ${zipName}`);
