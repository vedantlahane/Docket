import fs from "node:fs";
import path from "node:path";

const frontendRoot = path.resolve(import.meta.dirname, "..");
const openApiPath = path.join(frontendRoot, "src", "api", "openapi.json");
const outPath = path.join(frontendRoot, "src", "api", "generated", "openapi-paths.ts");

const raw = JSON.parse(fs.readFileSync(openApiPath, "utf-8")) as {
  paths?: Record<string, Record<string, unknown>>;
};

const HTTP_METHODS = new Set(["get", "post", "put", "patch", "delete"]);
const compactPaths: Record<string, string[]> = {};

for (const [routePath, pathItem] of Object.entries(raw.paths ?? {})) {
  const methods = Object.keys(pathItem)
    .map((m) => m.toLowerCase())
    .filter((m) => HTTP_METHODS.has(m))
    .sort();
  if (methods.length > 0) {
    compactPaths[routePath] = methods;
  }
}

const content = [
  "// Auto-generated from src/api/openapi.json. Do not edit manually.",
  `export const OPENAPI_PATHS: Record<string, readonly string[]> = ${JSON.stringify(compactPaths, null, 2)};`,
  "",
].join("\n");

fs.mkdirSync(path.dirname(outPath), { recursive: true });
fs.writeFileSync(outPath, content, "utf-8");
console.log(`Generated ${path.relative(frontendRoot, outPath)}`);
