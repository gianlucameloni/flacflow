// Interface consistency check: styles that bypass the theme tokens (docs/UI.md, "Automatic check").
// Existing uses are recorded in ui-baseline.json. The count of a file cannot grow, and a lower one is recorded.
// Usage: node scripts/check-ui.mjs [--update]
import fs from "node:fs";
import path from "node:path";

const root = path.resolve(import.meta.dirname, "../src");
const baselineFile = path.resolve(import.meta.dirname, "ui-baseline.json");

const RULES = {
  radius: {
    help: "fixed corner radius: use rounded-(--radius-control) or rounded-panel",
    match: /(?<![\w-])rounded(?:-(?:xs|sm|md|lg|xl|[2-4]xl))?(?![\w-])(?=[^<>]*["'`])/g,
  },
  palette: {
    help: "color outside the themes: use a semantic color of themes.css",
    match: /(?<![\w-])(?:text|bg|border|ring|outline|fill|stroke|divide)-(?:blue|cyan|emerald|fuchsia|lime|orange|pink|purple|rose|slate|stone|teal|violet|yellow)-\d{2,3}/g,
  },
  fontSize: {
    help: "font size in pixels, which ignores the text size of the browser: use text-caption, text-xs or rem",
    match: /text-\[\d+(?:\.\d+)?px\]|font-size:[^;{}]*?\b\d+(?:\.\d+)?px|font:[^;{}]*?\b\d+(?:\.\d+)?px/g,
  },
  buttonSize: {
    help: "Button with its own height or padding: use its size",
    match: /<Button\b[^>]*?className="[^"]*(?<![\w:-])(?:p|px|py|h|min-h)-[\w.[]/g,
  },
};

const files = [];
(function walk(dir) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, entry.name);
    if (entry.isDirectory()) { if (entry.name !== "i18n") walk(p); } else if (/\.(tsx?|css)$/.test(entry.name)) files.push(p);
  }
})(root);

const found = {};
const lines = {};
for (const file of files.sort()) {
  const text = fs.readFileSync(file, "utf8").replace(/\/\*[\s\S]*?\*\//g, (c) => c.replace(/[^\n]/g, " "));
  const name = path.relative(root, file).split(path.sep).join("/");
  for (const [rule, { match }] of Object.entries(RULES)) {
    if (rule !== "fontSize" && name.endsWith(".css")) continue;
    const hits = [...text.matchAll(match)];
    if (!hits.length) continue;
    (found[rule] ??= {})[name] = hits.length;
    lines[`${rule} ${name}`] = hits.map((m) => text.slice(0, m.index).split("\n").length);
  }
}

if (process.argv.includes("--update")) {
  fs.writeFileSync(baselineFile, JSON.stringify(found, null, 2) + "\n");
  console.log("ui check: baseline updated");
  process.exit(0);
}

const baseline = JSON.parse(fs.readFileSync(baselineFile, "utf8"));
const more = [];
const fewer = [];
for (const rule of Object.keys(RULES)) {
  for (const name of new Set([...Object.keys(found[rule] ?? {}), ...Object.keys(baseline[rule] ?? {})])) {
    const now = found[rule]?.[name] ?? 0;
    const before = baseline[rule]?.[name] ?? 0;
    if (now > before) more.push(`src/${name}: ${now} instead of ${before}, ${RULES[rule].help} (lines ${lines[`${rule} ${name}`].join(", ")})`);
    if (now < before) fewer.push(`src/${name}: ${rule} ${before} -> ${now}`);
  }
}
if (more.length) console.error(`ui check: styles outside the theme tokens\n${more.join("\n")}`);
if (fewer.length) console.error(`ui check: fewer exceptions than recorded, run "npm run check:ui -- --update"\n${fewer.join("\n")}`);
if (more.length || fewer.length) process.exit(1);
console.log(`ui check: ${Object.entries(found).map(([rule, by]) => `${rule} ${Object.values(by).reduce((a, b) => a + b, 0)}`).join(", ")} recorded exceptions`);
