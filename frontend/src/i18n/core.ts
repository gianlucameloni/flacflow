/** Language state and message lookup, free of React so non-component code (api client, toasts) can use it. */
import { en } from "./en";
import { it } from "./it";

export type Lang = "it" | "en";
export type LangChoice = "auto" | Lang;
export type MessageKey = keyof typeof it;
/** A message is a string, or a `one`/`other` pair picked with `Intl.PluralRules` from the `n` parameter. */
export type Message = string | { zero?: string; one: string; other: string };
export type Params = Record<string, string | number>;

/** A backend message (DESIGN 15.3): a stable `code` with parameters; `message` is the server's rendering in the
 * request language (used when the catalog has no entry for the code). Rows stored by earlier versions are plain text. */
export interface Msg {
  code: string;
  params?: Record<string, unknown>;
  message?: string;
}
export type MsgText = Msg | string | null | undefined;

const STORAGE_KEY = "flacflow.lang";
const catalogs: Record<Lang, Record<string, Message>> = { it, en };

/** Italian if the first browser language we support is Italian, English otherwise (DESIGN 15.1). */
export function detectBrowserLang(langs: readonly string[] = typeof navigator === "undefined" ? [] : navigator.languages): Lang {
  for (const l of langs) {
    const base = l.toLowerCase().split("-")[0];
    if (base === "it") return "it";
    if (base === "en") return "en";
  }
  return "en";
}

export function readChoice(): LangChoice {
  try {
    const v = localStorage.getItem(STORAGE_KEY);
    if (v === "it" || v === "en") return v;
  } catch {
    /* storage unavailable */
  }
  return "auto";
}

export function resolveLang(choice: LangChoice): Lang {
  return choice === "auto" ? detectBrowserLang() : choice;
}

let current: Lang = resolveLang(readChoice());
const listeners = new Set<() => void>();

if (typeof document !== "undefined") document.documentElement.lang = current;

export const getLang = (): Lang => current;
export const subscribeLang = (l: () => void) => {
  listeners.add(l);
  return () => listeners.delete(l);
};

export function setLangChoice(choice: LangChoice) {
  try {
    if (choice === "auto") localStorage.removeItem(STORAGE_KEY);
    else localStorage.setItem(STORAGE_KEY, choice);
  } catch {
    /* ignore */
  }
  const next = resolveLang(choice);
  // An explicit choice can resolve to the same language as Auto.
  current = next;
  if (typeof document !== "undefined") document.documentElement.lang = next;
  for (const l of listeners) l();
}

function interpolate(s: string, params?: Params): string {
  if (!params) return s;
  return s.replace(/\{(\w+)\}/g, (m, k: string) => (k in params ? String(params[k]) : m));
}

export function pick(msg: Message, lang: Lang, params?: Params): string {
  if (typeof msg === "string") return interpolate(msg, params);
  const n = Number(params?.n ?? 0);
  if (n === 0 && msg.zero !== undefined) return interpolate(msg.zero, params);
  const cat = new Intl.PluralRules(lang).select(n);
  return interpolate(cat === "one" ? msg.one : msg.other, params);
}

export function translate(key: MessageKey, params?: Params, lang: Lang = current): string {
  const msg = catalogs[lang][key] ?? it[key];
  return msg === undefined ? key : pick(msg, lang, params);
}

export function hasKey(key: string): key is MessageKey {
  return key in it;
}

/** Message template with `{name}` placeholders for rich content: returns the literal pieces and the names between them. */
export function templateParts(key: MessageKey, lang: Lang = current): string[] {
  const msg = catalogs[lang][key] ?? it[key];
  return (typeof msg === "string" ? msg : msg?.other ?? "").split(/(\{\w+\})/);
}

export function lookup(key: MessageKey, lang: Lang = current): Message {
  return catalogs[lang][key] ?? it[key] ?? key;
}

const isMsg = (v: unknown): v is Msg => typeof v === "object" && v !== null && typeof (v as Msg).code === "string";

function msgParam(v: unknown, lang: Lang): string | number {
  if (isMsg(v)) return msgText(v, lang);
  if (typeof v === "object" && v !== null && "$num" in v) {
    const n = String((v as { $num: unknown }).$num);
    return lang === "it" ? n.replace(".", ",") : n;
  }
  if (typeof v === "number" || typeof v === "string") return v;
  return v === null || v === undefined ? "" : String(v);
}

/** Text of a backend message in `lang`, from the frontend catalogs (keys `be.<code>`, generated from the backend
 * catalogs). Falls back to the server's `message`, then to the code; a plain string (legacy row) is shown as is. */
export function msgText(m: MsgText, lang: Lang = current): string {
  if (m === null || m === undefined) return "";
  if (typeof m === "string") return m;
  const p = m.params ?? {};
  if (m.code === "join") {
    const items = Array.isArray(p.items) ? (p.items as unknown[]) : [];
    return items.map((x) => msgParam(x, lang)).join(typeof p.sep === "string" ? p.sep : "; ");
  }
  if (m.code === "raw") return String(p.text ?? "");
  const key = `be.${m.code}`;
  const tpl = catalogs[lang][key];
  if (tpl === undefined) return m.message ?? m.code;
  const params: Params = {};
  for (const [k, v] of Object.entries(p)) params[k] = msgParam(v, lang);
  return pick(tpl, lang, params);
}

/** The code of a message ("" for a legacy plain text): behaviour is decided on codes, never on wording. */
export const msgCode = (m: MsgText): string => (isMsg(m) ? m.code : "");
/** A parameter of a message as text ("" when absent). */
export const msgParamOf = (m: MsgText, name: string): unknown => (isMsg(m) ? m.params?.[name] : undefined);
