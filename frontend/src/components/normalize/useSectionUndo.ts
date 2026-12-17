import { useRef, useState } from "react";
import type { CreditEdit } from "../../api/artistCredits";
import { type Choices, type PickValue, type Proposal, selection } from "./decisions";

interface Content {
  choices: Choices;
  credits: CreditEdit[];
  reviewNames?: boolean;
}

type Entry = Pick<Content, "credits" | "reviewNames"> | { before: Map<string, PickValue | undefined> };

// Only remember changed keys. Replaying a whole draft would roll back edits in other steps.
export function useSectionUndo(step: number, draft: Content, proposals: Proposal[], update: (patch: Partial<Content>) => void) {
  const [history, setHistory] = useState<Record<number, Entry[]>>({});
  const typing = useRef(false);
  const stack = history[step] ?? [];
  const { choices, credits, reviewNames } = draft;
  const fields = proposals.filter(p => step === (p.scope === "album" ? 2 : 3));
  const intl = fields.filter(p => p.intl && selection(p, choices).checked);

  function remember(entry: Entry) {
    // All keystrokes in one visit to a text input form one undo action.
    const input = document.activeElement;
    const text = input instanceof HTMLInputElement && input.type === "text";
    if (!text || !typing.current) {
      setHistory({ ...history, [step]: [...stack.slice(-99), entry] });
    }
    typing.current = text;
  }

  function changeChoices(next: Choices) {
    const before = new Map<string, PickValue | undefined>();
    for (const key of new Set([...Object.keys(choices), ...Object.keys(next)])) {
      if (choices[key] !== next[key]) before.set(key, choices[key]);
    }
    if (!before.size) return;
    remember({ before });
    update({ choices: next });
  }

  function changeCredits(next: CreditEdit[]) {
    remember({ credits, reviewNames });
    update({ credits: next, reviewNames: false });
  }

  function undo() {
    const entry = stack.at(-1);
    if (!entry) return;
    setHistory({ ...history, [step]: stack.slice(0, -1) });
    if ("before" in entry) {
      const next = { ...choices };
      for (const [key, value] of entry.before) {
        if (value) next[key] = value;
        else delete next[key];
      }
      update({ choices: next });
    } else update(entry);
  }

  function clearSection() {
    if (step === 1) return changeCredits([]);
    const next = { ...choices };
    for (const p of fields) {
      // Removing an explicit choice alone would re-enable preselected suggestions.
      if (p.selected) next[p.key] = { ...selection(p, {}), checked: false };
      else delete next[p.key];
    }
    changeChoices(next);
  }

  function uncheckIntl() {
    const next = { ...choices };
    for (const p of intl) next[p.key] = { ...selection(p, choices), checked: false };
    changeChoices(next);
  }

  return {
    changeChoices, changeCredits, undo, clearSection, uncheckIntl,
    canUndo: stack.length > 0,
    canClear: step === 1 ? credits.length > 0 : fields.some(p => selection(p, choices).checked || choices[p.key]?.manual),
    hasIntl: intl.length > 0,
    endTyping: () => { typing.current = false; },
    reset: () => { typing.current = false; setHistory({}); },
  };
}
