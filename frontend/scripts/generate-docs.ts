import fs from "node:fs";
import path from "node:path";
import { z } from "zod";
import { FEATURE_DEFINITIONS, getFeatureMode } from "@/api/features";
import { BACKEND_GAP_SPECS } from "@/api/gaps-registry";

const repoRoot = path.resolve(import.meta.dirname, "../..");
const docsDir = path.join(repoRoot, "docs");
fs.mkdirSync(docsDir, { recursive: true });

function renderFeaturesDoc(): string {
  const lines: string[] = [
    "# Docket Frontend Feature Status",
    "",
    "> Auto-generated from `frontend/src/api/features.ts` and `frontend/src/api/openapi.json` via `pnpm generate:docs`.",
    "",
    "| Section | Feature | Auto-Detected Mode | Env Override | Required Endpoints | Notes |",
    "| --- | --- | --- | --- | --- | --- |",
  ];

  for (const def of FEATURE_DEFINITIONS) {
    const mode = getFeatureMode(def.key).toUpperCase();
    const endpoints = def.requiredEndpoints
      .map((e) => `\`${e.method.toUpperCase()} ${e.path}\``)
      .join("<br/>");
    lines.push(
      `| ${def.sectionRef} | ${def.title} | **${mode}** | \`${def.envVar}\` | ${endpoints} | ${def.notes} |`,
    );
  }

  lines.push("");
  return lines.join("\n");
}

function toPrettyJsonSchema(schema: z.ZodType): string {
  return JSON.stringify(z.toJSONSchema(schema), null, 2);
}

function renderBackendGapsDoc(): string {
  const lines: string[] = [
    "# Backend API Gaps & Frontend Contracts",
    "",
    "> Auto-generated from `frontend/src/api/schemas/` and `frontend/src/api/gaps-registry.ts` via `pnpm generate:docs`.",
    "> Every `MOCK` endpoint below is live in MSW and defines the exact JSON contract expected from the FastAPI backend.",
    "",
    "## Summary Table",
    "",
    "| Feature Key | Method | Path | Purpose |",
    "| --- | --- | --- | --- |",
  ];

  for (const spec of BACKEND_GAP_SPECS) {
    lines.push(`| \`${spec.feature}\` | \`${spec.method}\` | \`${spec.path}\` | ${spec.title} |`);
  }

  lines.push("", "## Endpoint Contracts", "");

  for (const spec of BACKEND_GAP_SPECS) {
    lines.push(`### \`${spec.method} ${spec.path}\` — ${spec.title}`, "");
    lines.push(`- **Feature flag**: \`${spec.feature}\``);
    lines.push(`- **Notes**: ${spec.notes}`, "");

    if (spec.requestSchema) {
      lines.push(
        "**Request JSON Schema**:",
        "",
        "```json",
        toPrettyJsonSchema(spec.requestSchema),
        "```",
        "",
      );
    } else {
      lines.push("**Request Body**: None", "");
    }

    lines.push(
      "**Response JSON Schema**:",
      "",
      "```json",
      toPrettyJsonSchema(spec.responseSchema),
      "```",
      "",
    );
  }

  return lines.join("\n");
}

fs.writeFileSync(path.join(docsDir, "FEATURES.md"), renderFeaturesDoc(), "utf-8");
fs.writeFileSync(path.join(docsDir, "BACKEND_GAPS.md"), renderBackendGapsDoc(), "utf-8");
console.log("Generated docs/FEATURES.md and docs/BACKEND_GAPS.md");
