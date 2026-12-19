#!/usr/bin/env node
import { execFileSync } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const args = process.argv.slice(2);
const getFlag = (name) => {
  const idx = args.indexOf(name);
  return idx >= 0 ? args[idx + 1] : undefined;
};

const platform = getFlag("--target") ?? `${process.platform}-${process.arch}`;
const out = getFlag("--out") ?? join(root, `llm-sidecar-${platform}.vsix`);

const extraArgs = args.filter((a, i) => {
  if (a === "--target" || a === "--out") {
    return false;
  }
  if (args[i - 1] === "--target" || args[i - 1] === "--out") {
    return false;
  }
  return true;
});

const vsceArgs = [
  "--yes",
  "@vscode/vsce@4.1.1",
  "package",
  "--no-dependencies",
  "--target",
  platform,
  "--out",
  out,
  ...extraArgs,
];

// Windows ships npx as a command shim. Run its JS entry directly so
// paths containing spaces and forwarded arguments never pass through cmd.
const options = { cwd: root, stdio: "inherit" };
if (process.platform === "win32") {
  const cli = join(dirname(process.execPath), "node_modules", "npm", "bin", "npx-cli.js");
  execFileSync(process.execPath, [cli, ...vsceArgs], options);
} else {
  execFileSync("npx", vsceArgs, options);
}
console.log(`create-vsix: ${out}`);
