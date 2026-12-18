#!/usr/bin/env node
// Runner-contract wrapper for the TypeScript reference engine.
//   node conformance/ore-engine-stdio.mjs <mode>     (input on stdin, JSON on stdout)
//
// Modes (see conformance/README.md, "Runner contract"):
//   info       no stdin. Prints {"name","version","formatVersion"}.
//   engine     stdin: one .ore file.  stdout: the full engine output (computeAll).
//   portfolio  stdin: JSON array of {"label","deal"}.  stdout: the portfolio output.
//   lint       stdin: one .ore file.  stdout: {"schemaValid","issues":[{code,severity,path,message}]}.
//
// Exit codes: 0 ok, 1 internal error, 2 stdin is not valid JSON, 3 unknown mode.
// Nothing but the JSON result goes to stdout; diagnostics go to stderr.

import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import Ajv2020 from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import { computeAll, computePortfolio, lint, ENGINE_VERSION } from "../engine/dist/index.js";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const mode = process.argv[2];

function out(value) {
  process.stdout.write(JSON.stringify(value));
}

function readJsonStdin() {
  const text = readFileSync(0, "utf8");
  try {
    return JSON.parse(text);
  } catch (e) {
    process.stderr.write(`stdin is not valid JSON: ${e.message}\n`);
    process.exit(2);
  }
}

function schemaValidator() {
  const ajv = new Ajv2020({ allErrors: true });
  addFormats(ajv);
  const dir = join(root, "spec", "schema");
  for (const f of readdirSync(dir).filter((f) => f.endsWith(".schema.json"))) {
    ajv.addSchema(JSON.parse(readFileSync(join(dir, f), "utf8")));
  }
  return ajv.getSchema("https://oreformat.org/schema/0.1.0/ore.schema.json");
}

try {
  if (mode === "info") {
    out({ name: "ore-reference-engine-ts", version: ENGINE_VERSION, formatVersion: "0.1.0" });
  } else if (mode === "engine") {
    out(computeAll(readJsonStdin()));
  } else if (mode === "portfolio") {
    out(computePortfolio(readJsonStdin()));
  } else if (mode === "lint") {
    const deal = readJsonStdin();
    const issues = lint(deal).map((p) => ({ code: p.code, severity: p.severity, path: p.path ?? null, message: p.message }));
    out({ schemaValid: schemaValidator()(deal) === true, issues });
  } else {
    process.stderr.write(`unknown mode: ${mode ?? "<none>"} (expected info, engine, portfolio or lint)\n`);
    process.exit(3);
  }
} catch (e) {
  process.stderr.write(`internal error: ${e?.stack ?? e}\n`);
  process.exit(1);
}
