/** Stable route values and stage indices shared by direct links and saved drafts. */
export const guideStages = [
  ["identity", "metadata.identity"],
  ["names", "norm.names"],
  ["fields", "norm.dataAndCover"],
  ["summary", "norm.summary"],
] as const;

/** Resolve both current and legacy stage route names into the 4-step wizard index. */
export function stageIndex(field?: string): number {
  if (!field) return -1;
  if (field === "artists") return 1;
  if (field === "art") return 2;
  return guideStages.findIndex(([name]) => name === field);
}

/** Map legacy 6-step saved draft indices (0..5) onto the 4-step wizard. */
export function normalizeDraftStep(step: number, isLegacy = false): number {
  if (step < 0) return -1;
  if (!isLegacy && step < guideStages.length) return step;
  if (step === 0) return 0;
  if (step === 1 || step === 3) return 1;
  if (step === 2 || step === 4) return 2;
  return 3;
}

export function tagStage(tag: string) {
  if (/^(?:ARTIST|ALBUMARTIST)S?(?:_INTL)?$/.test(tag)) return guideStages[1];
  if (/^(?:ALBUM|TITLE)(?:_INTL)?$/.test(tag)) return guideStages[1];
  return guideStages[2];
}
