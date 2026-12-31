import { useRef, useState } from "react";
import type { CreditEdit } from "../../api/artistCredits";
import type { EditionSplit, GenreSelection, NameMode, NameScope } from "../../api/normalization";
import { type Choices, type PickValue, type Proposal, selection } from "./decisions";
import { isNameTag } from "./nameMode";

export interface SectionContent {
  split_edition?: EditionSplit;
  genres?: GenreSelection;
  choices: Choices;
  credits: CreditEdit[];
  reviewNames?: boolean;
  mode?: NameMode;
  scope?: Partial<Record<NameScope, NameMode>>;
  swap_all?: boolean;
  force_intl?: boolean;
  decisions?: Record<string, "use" | "keep">;
  reference?: string;
}

interface Entry {
  split_edition?: EditionSplit;
  genres?: GenreSelection;
  label?: string;
  before: Map<string, PickValue | undefined>;
  credits?: CreditEdit[];
  reviewNames?: boolean;
  mode?: NameMode;
  scope?: Partial<Record<NameScope, NameMode>>;
  swap_all?: boolean;
  force_intl?: boolean;
  decisions?: Record<string, "use" | "keep">;
}

// Keep section-scoped undo cleanly while allowing labeled atomic entries (mode switches, swaps, credit edits).
export function useSectionUndo(
  step: number,
  draft: SectionContent,
  proposals: Proposal[],
  update: (patch: Partial<SectionContent>) => void,
) {
  const [history, setHistory] = useState<Record<number, Entry[]>>({});
  const typing = useRef(false);
  const stack = history[step] ?? [];
  const { choices, credits, reviewNames, mode, scope, swap_all, force_intl, decisions } = draft;

  // Step 1 = unified Names (ARTIST, ALBUMARTIST, ALBUM, TITLE + *_INTL)
  // Step 2 = Data & Cover (all non-name schema fields)
  const fields = proposals.filter((p) => (step === 1 ? isNameTag(p.tag) : step === 2 ? !isNameTag(p.tag) : false));
  const intl = fields.filter((p) => p.intl && selection(p, choices).checked);

  function remember(entry: Entry) {
    // All keystrokes in one visit to a text input form one undo action.
    const input = document.activeElement;
    const text = input instanceof HTMLInputElement && input.type === "text";
    if (!text || !typing.current) {
      setHistory((prev) => ({ ...prev, [step]: [...(prev[step] ?? []).slice(-99), entry] }));
    }
    typing.current = text;
  }

  function changeChoices(next: Choices, retained?: CreditEdit[], label?: string, extra?: Partial<SectionContent>) {
    const before = new Map<string, PickValue | undefined>();
    for (const key of new Set([...Object.keys(choices), ...Object.keys(next)])) {
      if (choices[key] !== next[key]) before.set(key, choices[key]);
    }
    if (!before.size && !retained && !extra) return;
    remember({
      label,
      before,
      ...(retained !== undefined && { credits, reviewNames }),
      ...(extra && { mode, scope, swap_all, force_intl, decisions }),
    });
    update({ choices: next, ...(retained !== undefined && { credits: retained }), ...extra });
  }

  function changeCredits(next: CreditEdit[], label?: string) {
    remember({ label, credits, reviewNames, before: new Map() });
    update({ credits: next, reviewNames: false });
  }

  function recordPatch(patch: Partial<SectionContent>, label?: string) {
    const before = new Map<string, PickValue | undefined>();
    if (patch.choices) {
      for (const key of new Set([...Object.keys(choices), ...Object.keys(patch.choices)])) {
        if (choices[key] !== patch.choices[key]) before.set(key, choices[key]);
      }
    }
    remember({
      label,
      ...("split_edition" in patch && { split_edition: draft.split_edition }),
      ...("genres" in patch && { genres: draft.genres }),
      before,
      ...(patch.credits !== undefined && { credits, reviewNames }),
      mode,
      scope,
      swap_all,
      force_intl,
      decisions,
    });
    update(patch);
  }

  function undo() {
    const entry = stack.at(-1);
    if (!entry) return;
    setHistory((prev) => ({ ...prev, [step]: (prev[step] ?? []).slice(0, -1) }));
    const next = { ...choices };
    for (const [key, value] of entry.before) {
      if (value) next[key] = value;
      else delete next[key];
    }
    update({
      choices: next,
      ...("split_edition" in entry && { split_edition: entry.split_edition }),
      ...("genres" in entry && { genres: entry.genres }),
      ...(entry.credits !== undefined && { credits: entry.credits, reviewNames: entry.reviewNames }),
      ...(entry.mode !== undefined && { mode: entry.mode }),
      ...(entry.scope !== undefined && { scope: entry.scope }),
      ...(entry.swap_all !== undefined && { swap_all: entry.swap_all }),
      ...(entry.force_intl !== undefined && { force_intl: entry.force_intl }),
      ...(entry.decisions !== undefined && { decisions: entry.decisions }),
    });
  }

  function clearSection() {
    const next = { ...choices };
    const before = new Map<string, PickValue | undefined>();
    for (const p of fields) {
      before.set(p.key, choices[p.key]);
      if (p.selected || step === 1) next[p.key] = { ...selection(p, {}), checked: false };
      else delete next[p.key];
    }
    remember({
      ...(step === 2 && { split_edition: draft.split_edition, genres: draft.genres }),
      credits: step === 1 ? credits : undefined,
      reviewNames: step === 1 ? reviewNames : undefined,
      mode,
      scope,
      swap_all,
      decisions,
      before,
    });
    update({
      choices: next,
      ...(step === 2 && { split_edition: undefined, genres: undefined }),
      ...(step === 1 && { credits: [], reviewNames: false, scope: {}, swap_all: false, decisions: {} }),
    });
  }

  function uncheckIntl() {
    const next = { ...choices };
    for (const p of intl) next[p.key] = { ...selection(p, choices), checked: false };
    changeChoices(next);
  }

  return {
    changeChoices,
    changeCredits,
    recordPatch,
    undo,
    clearSection,
    uncheckIntl,
    canUndo: stack.length > 0,
    lastUndoLabel: stack.at(-1)?.label,
    canClear:
      (step === 2 && (!!draft.genres || !!draft.split_edition)) ||
      (step === 1 && (credits.length > 0 || Object.keys(decisions ?? {}).length > 0)) ||
      fields.some((p) => selection(p, choices).checked || choices[p.key]?.manual),
    hasIntl: intl.length > 0,
    endTyping: () => {
      typing.current = false;
    },
    reset: () => {
      typing.current = false;
      setHistory({});
    },
  };
}
