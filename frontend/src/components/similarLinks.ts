import type { SimilarItem, SimilarLinks, SimilarProvider } from "../api/types";

export const providers: { id: SimilarProvider; name: string }[] = [
  { id: "qobuz", name: "Qobuz" },
  { id: "itunes", name: "iTunes" },
  { id: "spotify", name: "Spotify" },
  { id: "tidal", name: "Tidal" },
];

export const similarKey = (item: SimilarItem) => `${item.artist}\n${item.album}\n${item.id ?? ""}`;
const services = { listenbrainz: "ListenBrainz", lastfm: "Last.fm" };
export const sourceNames = (item: SimilarItem) => item.sources.map(id => services[id]).join(" + ");
export const similarName = (item: SimilarItem) => [item.artist, item.album].filter(Boolean).join(" · ");

/** A search page on the provider's site, for items without a recorded page. */
export function searchLink(provider: SimilarProvider, item: SimilarItem, lang: string): string {
  const q = encodeURIComponent([item.artist, item.album].filter(Boolean).join(" "));
  const kind = item.album ? "albums" : "artists";
  const it = lang === "it";
  switch (provider) {
    case "qobuz": return `https://www.qobuz.com/${it ? "it-it" : "us-en"}/search?q=${q}&i=boutique`; // the player takes no query
    case "itunes": return `https://music.apple.com/${it ? "it" : "us"}/search?term=${q}`;
    case "spotify": return `https://open.spotify.com/search/${q}/${kind}`;
    case "tidal": return `https://tidal.com/search/${kind}?q=${q}`;
  }
}

function cell(value: string): string {
  // A leading formula character would run as a formula in a spreadsheet.
  const safe = /^\s*[=+\-@]|^[\t\r\n]/.test(value) ? `'${value}` : value;
  return /[",\r\n]/.test(safe) ? `"${safe.replaceAll('"', '""')}"` : safe;
}

export function similarCsv(seed: { artist: string; album?: string }, items: SimilarItem[],
  links: Record<string, SimilarLinks>, lang: string): string {
  const header = ["position", "type", "artist", "album", "source", "basis", "seed_artist", "seed_album", "musicbrainz_id", "in_library", "local_copies",
    ...providers.flatMap(p => [`${p.id}_url`, `${p.id}_link`])];
  const rows = items.map((item, i) => [
    String(i + 1), item.album ? "album" : "artist", item.artist, item.album, sourceNames(item), item.basis,
    seed.artist, seed.album ?? "", item.id ?? "",
    String(!!item.local.length), String(item.local.length),
    ...providers.flatMap(p => {
      const direct = links[similarKey(item)]?.[p.id];
      return [direct ?? searchLink(p.id, item, lang), direct ? "direct" : "search"];
    }),
  ]);
  return [header, ...rows].map(row => row.map(cell).join(",")).join("\r\n") + "\r\n";
}
