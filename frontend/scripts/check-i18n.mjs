// Catalog consistency check (DESIGN 15.5): the two catalogs have the same keys and the same placeholders,
// every key is used, and no literal text is left in the sources (scan-i18n.mjs).
// Usage: node scripts/check-i18n.mjs
import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import ts from "typescript";

const root = path.resolve(import.meta.dirname, "../src");

async function load(file, exportName) {
  const src = fs.readFileSync(path.join(root, "i18n", file), "utf8");
  const js = ts.transpileModule(src, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
  const mod = await import("data:text/javascript;base64," + Buffer.from(js).toString("base64"));
  return mod[exportName];
}

const it = await load("it.ts", "it");
const en = await load("en.ts", "en");
const errors = [];

const forms = (m) => (typeof m === "string" ? [m] : Object.values(m));
const placeholders = (m) => new Set(forms(m).flatMap((s) => [...s.matchAll(/\{(\w+)\}/g)].map((x) => x[1])));

for (const k of Object.keys(it)) if (!(k in en)) errors.push(`missing in en.ts: ${k}`);
for (const k of Object.keys(en)) if (!(k in it)) errors.push(`missing in it.ts: ${k}`);
for (const k of Object.keys(it)) {
  if (!(k in en)) continue;
  const a = placeholders(it[k]);
  const b = placeholders(en[k]);
  for (const p of a) if (!b.has(p)) errors.push(`${k}: placeholder {${p}} missing in en.ts`);
  for (const p of b) if (!a.has(p)) errors.push(`${k}: placeholder {${p}} missing in it.ts`);
  for (const [lang, m] of [["it", it[k]], ["en", en[k]]]) {
    if (typeof m !== "string" && (typeof m.one !== "string" || typeof m.other !== "string")) errors.push(`${k}: plural message in ${lang}.ts needs "one" and "other"`);
    if (typeof m !== "string" && !placeholders(m).has("n")) errors.push(`${k}: plural message in ${lang}.ts needs {n}`);
  }
}

// English copy follows American spelling, like the product name of each step (Normalize, Analyze).
const BRITISH = /\b\w*(?:nalys(?:e|ed|es|ing)|(?:ormal|eneral|andard|apital|ecogn|rgan|ptim|ustom|inim|axim|ynchron|nitial|qual|anit|ummar)is(?:e|ed|er|es|ing|ation)|[Cc]olour|avourite|ehaviour|ancell(?:ed|ing)|atalogue|entre|abelled|[Gg]rey)\w*\b/g;
for (const [k, m] of Object.entries(en)) {
  if (k.startsWith("settingsSearch.")) continue; // search terms keep both spellings
  for (const s of forms(m)) for (const [word] of s.replace(/\{\w+\}/g, "").matchAll(BRITISH)) errors.push(`${k}: "${word}" is British spelling in en.ts`);
}

// unused keys: a key counts as used when its full name is quoted in a source file, when its prefix is passed to
// labelMap()/dyn(), or when a template literal builds it (`prefix.${x}`).
const files = [];
(function walk(d) {
  for (const f of fs.readdirSync(d, { withFileTypes: true })) {
    const p = path.join(d, f.name);
    if (f.isDirectory()) { if (f.name !== "i18n") walk(p); } else if (/\.tsx?$/.test(f.name)) files.push(p);
  }
})(root);
const all = files.map((f) => fs.readFileSync(f, "utf8")).join("\n");
const prefixes = new Set([...all.matchAll(/(?:labelMap(?:<[^(]*?>)?|\bdyn)\(\s*["'`]([\w.]+)["'`]/g)].map((m) => m[1] + "."));
for (const m of all.matchAll(/`([\w.]+\.)\$\{/g)) prefixes.add(m[1]);
prefixes.add("be."); // backend messages: rendered by code (msgText), the catalogs mirror backend/flacflow/i18n
for (const k of Object.keys(it)) {
  const used = all.includes(`"${k}"`) || all.includes(`'${k}'`) || [...prefixes].some((p) => k.startsWith(p));
  if (!used) errors.push(`unused key: ${k}`);
}

if (errors.length) {
  console.error(errors.join("\n"));
  console.error(`i18n check: ${errors.length} problem(s)`);
  process.exit(1);
}
console.log(`i18n check: ${Object.keys(it).length} keys, catalogs match`);
const scan = spawnSync(process.execPath, [path.resolve(import.meta.dirname, "scan-i18n.mjs")], { stdio: "inherit" });
process.exit(scan.status ?? 1);
