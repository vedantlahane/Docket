import fs from "node:fs";
import path from "node:path";
import { z } from "zod";
import { BACKEND_GAP_SPECS } from "@/api/gaps-registry";
import * as allSchemas from "@/api/schemas";

const repoRoot = path.resolve(import.meta.dirname, "../..");
const contractsDir = path.join(repoRoot, "contracts");
fs.mkdirSync(contractsDir, { recursive: true });

const exportedSchemas: Record<string, unknown> = {};
for (const [name, maybeSchema] of Object.entries(allSchemas)) {
  if (name.endsWith("Schema") && maybeSchema instanceof z.ZodType) {
    exportedSchemas[name] = z.toJSONSchema(maybeSchema);
  }
}

const gapEndpoints: Record<
  string,
  { feature: string; requestSchema: unknown | null; responseSchema: unknown }
> = {};
for (const spec of BACKEND_GAP_SPECS) {
  gapEndpoints[`${spec.method} ${spec.path}`] = {
    feature: spec.feature,
    requestSchema: spec.requestSchema ? z.toJSONSchema(spec.requestSchema) : null,
    responseSchema: z.toJSONSchema(spec.responseSchema),
  };
}

const outPath = path.join(contractsDir, "frontend-schemas.json");
fs.writeFileSync(
  outPath,
  `${JSON.stringify({ schemas: exportedSchemas, gapEndpoints }, null, 2)}\n`,
  "utf-8",
);
console.log(
  `Exported ${Object.keys(exportedSchemas).length} schemas and ${Object.keys(gapEndpoints).length} gap endpoint contracts to ${outPath}`,
);
