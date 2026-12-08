import { createContext, Fragment, useContext, useMemo, useSyncExternalStore, type ReactNode } from "react";
import {
  getLang,
  hasKey,
  lookup,
  msgText,
  pick,
  readChoice,
  setLangChoice,
  subscribeLang,
  templateParts,
  translate,
  type Lang,
  type LangChoice,
  type MessageKey,
  type MsgText,
  type Params,
} from "./core";

export { detectBrowserLang, getLang, hasKey, msgCode, msgParamOf, msgText, setLangChoice, translate, type Lang, type LangChoice, type MessageKey, type Msg, type MsgText, type Params } from "./core";
export { fmtDateTime, fmtDay, fmtNumber, fmtSize, fmtTime, formatKhz } from "./format";

export interface TFn {
  (key: MessageKey, params?: Params): string;
  /** `prefix.value` lookup for backend enum values; falls back to `fallback` (default: the raw value). */
  dyn(prefix: string, value: string | null | undefined, fallback?: string): string;
  /** Message with rich placeholders: `{name}` is replaced by the matching node. */
  rich(key: MessageKey, nodes: Record<string, ReactNode>): ReactNode;
  /** Text of a backend message (code + params) in the active language; legacy plain text is shown as is. */
  msg(m: MsgText): string;
  lang: Lang;
}

function makeT(lang: Lang): TFn {
  const t = ((key: MessageKey, params?: Params) => translate(key, params, lang)) as TFn;
  t.lang = lang;
  t.dyn = (prefix, value, fallback) => {
    const k = `${prefix}.${value ?? ""}`;
    return hasKey(k) ? translate(k, undefined, lang) : (fallback ?? value ?? "");
  };
  t.msg = (m) => msgText(m, lang);
  t.rich = (key, nodes) => {
    const parts = templateParts(key, lang);
    return parts.map((p, i) => {
      const m = /^\{(\w+)\}$/.exec(p);
      return <Fragment key={i}>{m && m[1]! in nodes ? nodes[m[1]!] : p}</Fragment>;
    });
  };
  return t;
}

const tCache: Partial<Record<Lang, TFn>> = {};
/** Non-React `t` bound to the current language (toasts, query callbacks). */
export function tNow(): TFn {
  const l = getLang();
  return (tCache[l] ??= makeT(l));
}
/** Text of a backend message in the active language (non-React code: toasts, query callbacks). */
export const tMsg = (m: MsgText) => msgText(m);
/** Same as `tNow()(key, params)`. */
export const t = (key: MessageKey, params?: Params) => translate(key, params);

/** Lookup table backed by the catalog (`prefix.value` keys), resolved at access time so it follows the language.
 * Unknown values give `undefined`, like a plain object, so `map[x] ?? x` keeps working. */
export function labelMap<K extends string = string>(prefix: string): Record<K, string> {
  return new Proxy({} as Record<K, string>, {
    get: (_t, k) => (typeof k === "string" && hasKey(`${prefix}.${k}`) ? translate(`${prefix}.${k}` as MessageKey) : undefined),
  });
}

const LangContext = createContext<Lang>(getLang());

export function I18nProvider({ children }: { children: ReactNode }) {
  const lang = useSyncExternalStore(subscribeLang, getLang);
  return <LangContext.Provider value={lang}>{children}</LangContext.Provider>;
}

export function useLang(): Lang {
  return useContext(LangContext);
}

/** `const t = useT()`: the component re-renders when the language changes. */
export function useT(): TFn {
  const lang = useContext(LangContext);
  return useMemo(() => (tCache[lang] ??= makeT(lang)), [lang]);
}

export function useLangChoice(): [LangChoice, (c: LangChoice) => void] {
  useContext(LangContext); // re-render on change
  return [readChoice(), setLangChoice];
}

export { lookup, pick };
