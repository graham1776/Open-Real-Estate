#!/usr/bin/env node
// Runs the TypeScript reference engine on JSON read from stdin and prints the result.
// The Python tests call this to compare the port against the reference on inputs that
// have no golden file (lint messages, schema-invalid deals, one-deal portfolios).
//
//   {"op": "compute",   "deal": {...}}      -> {"text": "<computeAll output, 2-space JSON>"}
//   {"op": "portfolio", "entries": [...]}   -> {"text": "<computePortfolio output>"}
//   {"op": "lint",      "deal": {...}}      -> {"issues": [{severity, code, message, path?}, ...]}
//
// A reference engine that throws is reported as {"threw": "<message>"}.

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const { computeAll, computePortfolio, lint } = await import(pathToFileURL(join(here, "..", "..", "engine", "dist", "index.js")).href);
const request = JSON.parse(readFileSync(0, "utf8"));
const run = {
  compute: () => ({ text: JSON.stringify(computeAll(request.deal), null, 2) }),
  portfolio: () => ({ text: JSON.stringify(computePortfolio(request.entries), null, 2) }),
  lint: () => ({ issues: lint(request.deal) }),
}[request.op];
let result;
try {
  result = run();
} catch (error) {
  result = { threw: String(error && error.message) };
}
process.stdout.write(JSON.stringify(result));
