/** Stable route values and stage indices shared by direct links and saved drafts. */
export const guideStages = [
  ["identity", "metadata.identity"],
  ["artists", "norm.artists"],
  ["fields", "norm.album"],
  ["names", "norm.tracks"],
  ["art", "metadata.art"],
  ["summary", "norm.summary"],
] as const;

export function tagStage(tag: string) {
  if (/^(?:ARTIST|ALBUMARTIST)S?(?:_INTL)?$/.test(tag)) return guideStages[1];
  if (/^(?:TITLE(?:_INTL)?|TRACKNUMBER|TRACKTOTAL|DISCNUMBER|ISRC)$/.test(tag)) return guideStages[3];
  return guideStages[2];
}
