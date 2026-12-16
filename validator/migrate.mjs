// ore migrate: a chain of pure step functions, one per format-version line.
// A step takes a deal and returns { deal, changes }. It never mutates its input.
// The registry is empty today: 0.1.x is the only line. Design: docs/design/migration.md.

export const VERSION_PATTERN = /^(\d+)\.(\d+)\.(\d+)$/;

// The format version this tool reads and writes. Independent of the engine and
// CLI package versions; bump it only when the schema pattern moves to a new line.
export const SUPPORTED_FORMAT = "0.1.0";

// { from: "0.1", to: "0.2", name: "...", apply(deal) -> { deal, changes: [{ op, path, to? }] } }
export const STEPS = [];

const line = (v) => v.split(".").slice(0, 2).join(".");
const order = (l) => l.split(".").map(Number);
const cmp = (a, b) => order(a)[0] - order(b)[0] || order(a)[1] - order(b)[1];

function leafPaths(value, path = "", out = new Set()) {
  if (value !== null && typeof value === "object") {
    const keys = Object.keys(value);
    if (keys.length === 0) out.add(path || "/");
    for (const k of keys) leafPaths(value[k], `${path}/${k}`, out);
  } else out.add(path);
  return out;
}

// Paths that vanished must be explained by a declared rename or remove.
function lostPaths(before, after, changes) {
  const kept = leafPaths(after);
  const declared = changes.filter((c) => c.op === "rename" || c.op === "remove").map((c) => c.path);
  const lost = [...leafPaths(before)].filter(
    (p) => !kept.has(p) && !declared.some((d) => p === d || p.startsWith(d + "/")),
  );
  // A declared rename must really land: its target has to exist in the output.
  const missing = changes
    .filter((c) => c.op === "rename" && !(has(after, c.to)))
    .map((c) => `${c.path} (renamed to ${c.to}, which is absent)`);
  return [...lost, ...missing];
}

function has(value, path) {
  let at = value;
  for (const k of String(path).split("/").slice(1)) {
    if (at === null || typeof at !== "object" || !Object.hasOwn(at, k)) return false;
    at = at[k];
  }
  return true;
}

export function migrate(input, { to, current, steps = STEPS } = {}) {
  const from = input?.formatVersion;
  if (typeof from !== "string" || !VERSION_PATTERN.test(from)) {
    return { status: "invalid", message: `formatVersion ${JSON.stringify(from)} is not MAJOR.MINOR.PATCH.` };
  }
  const goal = line(to ?? current);
  if (!/^\d+\.\d+$/.test(goal)) return { status: "invalid", message: `--to ${to} is not a version.` };
  if (line(from) === goal) return { status: "current", message: `Already current (${from}); nothing to do.` };
  if (cmp(line(from), goal) > 0) {
    return { status: "newer", message: `File is ${from}, newer than target ${goal}. Upgrade the tool; downgrades are not supported.` };
  }

  for (const s of steps) {
    if (s.from === s.to) throw new Error(`step ${s.name} has from === to (${s.from}); a step must advance one line`);
  }
  let deal = structuredClone(input);
  const applied = [];
  const changes = [];
  for (let at = line(from); at !== goal; ) {
    const step = steps.find((s) => s.from === at);
    if (!step || cmp(step.to, goal) > 0) {
      return { status: "no-path", message: `No migration path from ${at} to ${goal}${applied.length ? ` (stopped after ${applied.join(", ")})` : ""}.` };
    }
    const result = step.apply(deal);
    const lost = lostPaths(deal, result.deal, result.changes);
    if (lost.length) throw new Error(`step ${step.name} dropped undeclared data: ${lost.join(", ")}`);
    deal = result.deal;
    changes.push(...result.changes);
    applied.push(step.name);
    at = step.to;
  }
  deal.formatVersion = `${goal}.0`;
  changes.unshift({ op: "set", path: "/formatVersion", from, to: deal.formatVersion });
  const note = `Migrated from format ${from} to ${deal.formatVersion} by ore migrate (${applied.join(", ")}).`;
  if (deal.provenance && typeof deal.provenance === "object") {
    deal.provenance.notes = deal.provenance.notes ? `${deal.provenance.notes}\n${note}` : note;
  }
  return { status: "migrated", deal, changes, applied, message: note };
}
