import fs from "node:fs";
import path from "node:path";
import zlib from "node:zlib";

const BUDGET_BYTES = 200 * 1024; // 200 KB gzipped
const distDir = path.resolve(import.meta.dirname, "..", "dist");
const indexHtmlPath = path.join(distDir, "index.html");

if (!fs.existsSync(indexHtmlPath)) {
  console.error("dist/index.html not found. Run pnpm build first.");
  process.exit(1);
}

const html = fs.readFileSync(indexHtmlPath, "utf-8");
const entryAssets = new Set<string>();

for (const match of html.matchAll(/(?:src|href)="\/(assets\/[^"]+\.js)"/g)) {
  const rel = match[1];
  if (rel) {
    entryAssets.add(rel);
  }
}

function gzipSizeOf(relAsset: string): number {
  const fullPath = path.join(distDir, relAsset);
  if (!fs.existsSync(fullPath)) {
    return 0;
  }
  const raw = fs.readFileSync(fullPath);
  return zlib.gzipSync(raw, { level: 9 }).length;
}

function collectStaticGraph(startRel: string, visited = new Set<string>()): Set<string> {
  if (visited.has(startRel)) {
    return visited;
  }
  const fullPath = path.join(distDir, startRel);
  if (!fs.existsSync(fullPath)) {
    return visited;
  }
  visited.add(startRel);
  const code = fs.readFileSync(fullPath, "utf-8");
  for (const match of code.matchAll(/from"\.\/([^"]+\.js)"/g)) {
    const dep = match[1];
    if (dep) {
      collectStaticGraph(`assets/${dep}`, visited);
    }
  }
  return visited;
}

const assetsDir = path.join(distDir, "assets");
const assetFiles = fs.readdirSync(assetsDir);

function findFirstMatch(prefix: string): string | undefined {
  return assetFiles.find((name) => name.startsWith(prefix) && name.endsWith(".js"));
}

function sumGraph(files: Set<string>): number {
  let total = 0;
  for (const file of files) {
    total += gzipSizeOf(file);
  }
  return total;
}

const entryGraph = new Set<string>(entryAssets);
for (const ref of entryAssets) {
  collectStaticGraph(ref, entryGraph);
}
const entryTotalGz = sumGraph(entryGraph);

console.log("Initial entry scripts & static imports:");
for (const item of [...entryGraph].sort()) {
  console.log(`  - ${item}: ${(gzipSizeOf(item) / 1024).toFixed(2)} KB gz`);
}
console.log(`Entry total: ${(entryTotalGz / 1024).toFixed(2)} KB gz`);

function measureRoute(prefix: string): { routeFile: string; totalGz: number; added: string[] } {
  const match = findFirstMatch(prefix);
  if (!match) {
    return { routeFile: `${prefix}(missing)`, totalGz: entryTotalGz, added: [] };
  }
  const routeRel = `assets/${match}`;
  const fullGraph = new Set<string>(entryGraph);
  collectStaticGraph(routeRel, fullGraph);
  const added = [...fullGraph].filter((file) => !entryGraph.has(file)).sort();
  return {
    routeFile: routeRel,
    totalGz: sumGraph(fullGraph),
    added,
  };
}

const loginBudget = measureRoute("login-");
const queueBudget = measureRoute("queue-");

console.log(
  `Initial + /login (${loginBudget.routeFile}): ${(loginBudget.totalGz / 1024).toFixed(2)} KB gz (added: ${loginBudget.added.join(", ") || "none"})`,
);
console.log(
  `Initial + /queue (${queueBudget.routeFile}): ${(queueBudget.totalGz / 1024).toFixed(2)} KB gz (added: ${queueBudget.added.join(", ") || "none"})`,
);

if (loginBudget.totalGz > BUDGET_BYTES || queueBudget.totalGz > BUDGET_BYTES) {
  console.error("Bundle budget exceeded 200 KB gzipped.");
  process.exit(1);
}

console.log("Bundle budget check passed (< 200 KB gzipped).");
