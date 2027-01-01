import { mkdir, readFile, readdir, writeFile } from "node:fs/promises";
import { relative, resolve } from "node:path";
import { ALL_TOOL_TARGETS, generate } from "rulesync";

const ids = new Map([
  ["claudecode", "claude-code"],
  ["codexcli", "codex"],
  ["copilot", "vs-code"],
  ["dsh", "deepseek-harness"],
]);
const helperTargets = new Set(["claudecode", "codexcli", "copilot", "cursor"]);
const established = new Set([...ids.keys(), "cursor", "opencode"]);

// Old target names stay aliases in Rulesync. Ship the current form for each app.
const oldTargets = new Set(["claudecode-legacy", "opencodev1"]);
const configPath = resolve("rulesync.jsonc");
await writeFile(configPath, "{}\n");

async function render(target, input, destination, features) {
  const output = resolve(destination);
  await mkdir(output, { recursive: true });
  await generate({
    targets: [target], inputRoots: [resolve(input)], outputRoots: [output], features,
    configPath, silent: true,
  });
  const entries = await readdir(output, { recursive: true, withFileTypes: true });
  const paths = entries.filter((entry) => entry.isFile())
    .map((entry) => resolve(entry.parentPath, entry.name)).sort();
  return Object.fromEntries(await Promise.all(paths.map(async (path) => [
    relative(output, path).replaceAll("\\", "/"), await readFile(path, "utf8"),
  ])));
}

const apps = {};
for (const target of ALL_TOOL_TARGETS) {
  if (target.endsWith("-plugin") || oldTargets.has(target)) continue;
  const output = `projects/${target}`;
  const serverFiles = await render(target, "source", output, ["mcp"]);
  const servers = Object.keys(serverFiles).filter((path) =>
    serverFiles[path].includes("alphalattice-mcp"));
  if (!servers.length && !established.has(target)) continue;
  const features = ["rules", "skills", ...(helperTargets.has(target) ? ["subagents"] : [])];
  const files = await render(target, "source", output, features);
  if (!Object.keys(files).some((path) => path.endsWith("/SKILL.md"))) {
    if (established.has(target)) throw new Error(`No skill for ${target}`);
    continue;
  }
  apps[ids.get(target) ?? target] = { target, servers, files };
}

const metadata = JSON.parse(await readFile("metadata.json", "utf8"));
const portable = {
  $schema: "https://agent-plugins.org/schemas/1.1.0/plugin.schema.json",
  ...metadata,
};
const output = resolve("plugins/portable");
await mkdir(output, { recursive: true });
// Copilot validates and keeps the portable manifest. Codex's 1.0 reader
// still has its own legacy entry, provided at the package's existing installation path.
await writeFile(resolve(output, "plugin.json"), JSON.stringify(portable, null, 2) + "\n");
const plugin = await render("copilotcli-plugin", "plugin-source", output, ["skills", "mcp", "hooks"]);
const codexPlugin = await render(
  "codexcli-plugin", "plugin-source", "plugins/codex", ["mcp", "hooks"],
);
const hooks = codexPlugin["hooks/hooks.json"];
if (!hooks) throw new Error("The generated portable plugin has no hook declaration");
plugin["hooks.json"] = hooks;
await writeFile("files.json", JSON.stringify({apps, plugins: {portable: plugin}}));
