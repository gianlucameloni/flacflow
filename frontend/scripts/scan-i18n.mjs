// Lint-like scan: user-visible literal text left outside the catalogs (DESIGN 15.5).
// Usage: node scripts/scan-i18n.mjs [--list]   Fails (exit 1) when anything is found.
// A line (or the line above) containing "i18n-ignore" is skipped.
import fs from "node:fs";
import path from "node:path";
import ts from "typescript";

const ALLOW = new Set(JSON.parse(fs.readFileSync(path.resolve(import.meta.dirname, "./i18n-allow.json"), "utf8")));
const root = path.resolve(import.meta.dirname, "../src");
const SKIP = [/[\\/]i18n[\\/]/, /api[\\/]types\.ts$/];
const TEXT_ATTRS = new Set(["placeholder", "title", "aria-label", "alt", "label", "aria-description", "aria-placeholder", "emptyText", "subtitle", "description", "hint", "heading", "legend", "tooltip", "text", "message", "confirmLabel", "cancelLabel", "actionLabel"]);
// props/keys whose string values are never prose
const CODE_KEYS = new Set(["className", "type", "key", "id", "name", "to", "href", "role", "variant", "size", "tone", "kind", "data-testid", "testId", "queryKey", "method", "mode", "accept", "target", "rel", "htmlFor", "autoComplete", "inputMode", "value", "from", "d", "viewBox", "fill", "stroke", "style", "dir", "align", "side", "tag", "icon", "field", "col", "column", "accessorKey", "sort", "status", "event", "format", "preset", "scope", "code", "provider", "dest", "destination", "orient", "view", "lang", "color"]);

const files = [];
(function walk(d) {
  for (const f of fs.readdirSync(d, { withFileTypes: true })) {
    const p = path.join(d, f.name);
    if (f.isDirectory()) walk(p);
    else if (/\.(tsx?)$/.test(f.name) && !SKIP.some((r) => r.test(p))) files.push(p);
  }
})(root);

const hasLetters = (s) => /\p{L}{2,}/u.test(s);
// code-like: identifiers, paths, units, css, urls, mime, templates, extensions, symbols
const CODE = [
  /^[\w.:/#@%+*()[\]{}<>=!?&|~^$\\,;'"`_-]*$/, // no whitespace and only ascii code chars (identifiers, paths, units, keys)
  /^\W+$/u,
  /^(https?:|\/|\.|#|%|\{|<|\$)/,
];
const BRANDS = /^(FlacFlow|FLAC|MP3|Opus|AAC|M4A|OGG|WAV|ALAC|MD5|CRC|ID3|Jellyfin|Plex|Navidrome|Gotify|ntfy|Webhook|URL|JSON|CSV|PDF|ReplayGain|Bandcamp|Qobuz|Beatport|Spotify|MusicBrainz|Discogs|Hi-Res|kHz|Hz|dB|kbps|GB|MB|kB|bit|SoX|ffmpeg|flac|NAS|SSE|API|HTTP|HTTPS|UTF-8|Unraid|Caddy|TOTP)$/;
function isProse(s) {
  const t = s.replace(/\s+/g, " ").trim();
  if (!hasLetters(t)) return false;
  if (BRANDS.test(t)) return false;
  if (/^[\w.:/#@%+*()[\]{}<>=!?&|~^$\\,;'"`_-]*$/.test(t) && !/^[A-ZÀ-Ý][a-zà-ÿ]{2,}$/.test(t)) return false; // code-like single token (not Capitalised word)
  if (/^[A-Z0-9_.\-+/ ]+$/.test(t) && !/\s/.test(t)) return false; // CONSTANT / tag key
  if (/^[%{%$]/.test(t) && !/\s/.test(t)) return false;
  // multi-word with letters, or capitalised single word
  if (/\p{L}{2,}\s+\S/u.test(t) || /\S\s+\p{L}{2,}/u.test(t)) {
    // template-like or css: tailwind classes
    if (/^[\w:[\]/.%#!()-]+(\s+[\w:[\]/.%#!()-]+)+$/.test(t) && /(flex|px-|py-|text-|bg-|border|gap-|w-|h-|rounded|dark:|hover:|items-|justify-|font-|space-|min-|max-|grid|block|hidden|inline|sr-only|overflow|truncate|cursor|opacity|ring|shadow|underline|transition|animate|shrink|grow|self-|order-|col-|row-|top-|left-|right-|bottom-|z-|fixed|absolute|relative|sticky|whitespace|break-|leading-|tracking-|tabular|uppercase|lowercase|capitalize|italic|accent-|outline|focus|disabled|select-|pointer|resize|appearance|list-|divide|backdrop|from-|to-|via-|-translate|-mx|-my|mx-|my-|mt-|mb-|ml-|mr-|pt-|pb-|pl-|pr-|p-|m-|size-|btn|input|link|chip)/.test(t)) return false;
    return true;
  }
  return /^[A-ZÀ-Ý][a-zà-ÿ]{2,}/.test(t);
}

const found = [];
for (const file of files) {
  const text = fs.readFileSync(file, "utf8");
  const lines = text.split("\n");
  const sf = ts.createSourceFile(file, text, ts.ScriptTarget.ES2022, true, file.endsWith("x") ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  const report = (node, kind, s) => {
    if (ALLOW.has(s.replace(/\s+/g, " ").trim())) return;
    const { line } = sf.getLineAndCharacterOfPosition(node.getStart());
    if (/i18n-ignore/.test(lines[line] ?? "") || /i18n-ignore/.test(lines[line - 1] ?? "")) return;
    found.push(`${path.relative(root, file)}:${line + 1}  [${kind}] ${JSON.stringify(s.replace(/\s+/g, " ").trim().slice(0, 70))}`);
  };
  const keyName = (n) => (n && (ts.isIdentifier(n) || ts.isStringLiteral(n)) ? n.text : null);
  const visit = (node) => {
    if (ts.isJsxText(node)) {
      const s = node.getText();
      if (hasLetters(s) && !BRANDS.test(s.trim())) report(node, "jsx-text", s);
    } else if (
      (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node) || ts.isTemplateHead(node) || ts.isTemplateMiddle(node) || ts.isTemplateTail(node))
    ) {
      const p = node.parent;
      const s = node.text;
      let skip = false;
      if (ts.isImportDeclaration(p) || ts.isExportDeclaration(p) || ts.isLiteralTypeNode(p) || ts.isExternalModuleReference(p)) skip = true;
      if (ts.isPropertyAssignment(p) && p.name === node) skip = true; // object key
      if (ts.isElementAccessExpression(p) && p.argumentExpression === node) skip = true;
      if (ts.isCaseClause(p)) skip = true;
      if (ts.isBinaryExpression(p) && [ts.SyntaxKind.EqualsEqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsEqualsToken, ts.SyntaxKind.EqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsToken].includes(p.operatorToken.kind)) skip = true;
      if (ts.isJsxAttribute(p)) { const n = p.name.getText(); if (!TEXT_ATTRS.has(n)) skip = true; }
      if (ts.isJsxExpression(p) && ts.isJsxAttribute(p.parent)) { const n = p.parent.name.getText(); if (!TEXT_ATTRS.has(n)) skip = true; }
      if (ts.isPropertyAssignment(p) && CODE_KEYS.has(keyName(p.name) ?? "")) skip = true;
      if (ts.isCallExpression(p) && ts.isIdentifier(p.expression) && ["cn", "clsx", "useState", "usePersistentState", "useRef", "createContext", "queryKey"].includes(p.expression.text)) skip = true;
      if (ts.isCallExpression(p) && ts.isPropertyAccessExpression(p.expression) && ["querySelector", "querySelectorAll", "getItem", "setItem", "removeItem", "addEventListener", "removeEventListener", "invalidateQueries", "closest", "matches", "test", "startsWith", "endsWith", "includes", "split", "join", "replace", "replaceAll", "padStart", "padEnd", "append", "get", "set", "has", "setQueryData", "getQueryData", "toLocaleString", "toLocaleDateString", "localeCompare", "normalize", "indexOf", "toFixed", "setAttribute", "getAttribute"].includes(p.expression.name.text)) skip = true;
      // template pieces: only the literal chunks of a template whose own chunks are prose
      if (!skip && isProse(s)) {
        // ignore strings that are the className-ish value of any attribute named className inside template
        let anc = p, cls = false;
        for (let i = 0; i < 6 && anc; i++, anc = anc.parent) if (ts.isJsxAttribute(anc) && anc.name.getText() === "className") cls = true;
        if (!cls) report(node, "string", s);
      }
    }
    ts.forEachChild(node, visit);
  };
  visit(sf);
}
if (process.argv.includes("--list") || found.length) console.log(found.join("\n"));
console.log(`i18n scan: ${found.length} literal string(s) outside the catalogs`);
process.exit(found.length ? 1 : 0);
