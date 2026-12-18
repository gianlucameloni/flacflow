export function formatCodes(value: string): string {
  return Array.from(value, ch => "U+" + ch.codePointAt(0)!.toString(16).toUpperCase().padStart(4, "0")).join(" ");
}

export function parseCodes(input: string): string | null {
  if (!input.trim()) return "";
  let value = "";
  for (const token of input.trim().split(/\s+/)) {
    const match = /^(?:U\+)?([0-9a-f]{4,6})$/i.exec(token);
    if (!match?.[1]) return null;
    const point = parseInt(match[1], 16);
    if (point > 0x10ffff || (point >= 0xd800 && point <= 0xdfff) ||
        point < 32 || point === 127 || point === 47 || point === 92) return null;
    value += String.fromCodePoint(point);
  }
  return value;
}
