import type { AlbumSummary, Destination, ExportPlan } from "../api/types";
import { albumTitle, flacSummary } from "../lib";

export type CauseKind = "missing-tag" | "corrupt" | "empty-name" | "empty-segment" | "collision" | "source" | "other";

export interface ErrorGroup {
  key: string;
  albumId: number;
  albumName: string;
  kind: CauseKind;
  /** one-line title, e.g. «6 tracce senza TRACKNUMBER» */
  title: string;
  /** probable cause and the way out, in Italian */
  cause: string;
  trackIds: number[];
  destinations: Destination[];
  /** the raw messages the group was built from (first few) */
  messages: string[];
  hasCover: boolean;
  /** corrupt tracks that can be forced */
  forceable: number[];
}

interface Classified {
  kind: CauseKind;
  key: string;
  /** noun phrase for N tracks */
  phrase: (n: number) => string;
}

/** Template variable -> the tag the user has to fill in. */
const VAR_TAG: Record<string, string> = { track: "TRACKNUMBER", disc: "DISCNUMBER", year: "DATE", tracktotal: "TRACKTOTAL", disctotal: "DISCTOTAL" };
const tagOf = (v: string) => v.split("|").map((x) => VAR_TAG[x.trim().toLowerCase()] ?? x.trim().toUpperCase()).join(" / ");

const trk = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

export function classify(msg: string): Classified {
  let m = /^Tag obbligatorio mancante per il template: \{(.+)\}$/.exec(msg);
  if (m) {
    const v = m[1] as string;
    return { kind: "missing-tag", key: `missing:${v}`, phrase: (n) => `${trk(n, "traccia senza", "tracce senza")} ${tagOf(v)}` };
  }
  if (msg.startsWith("File sorgente corrotto")) return { kind: "corrupt", key: "corrupt", phrase: (n) => trk(n, "traccia corrotta", "tracce corrotte") };
  m = /^Il valore di \{(.+)\} diventa vuoto dopo la sanificazione del nome$/.exec(msg);
  if (m) return { kind: "empty-name", key: `empty:${m[1]}`, phrase: (n) => `${trk(n, "traccia con", "tracce con")} {${m![1]}} vuoto dopo la sanificazione` };
  m = /^Segmento di percorso vuoto perché mancano: (.+)$/.exec(msg);
  if (m) return { kind: "empty-segment", key: `seg:${m[1]}`, phrase: (n) => `${trk(n, "traccia", "tracce")} con segmento di percorso vuoto (mancano ${m![1]})` };
  if (msg.startsWith("Stesso file di destinazione")) return { kind: "collision", key: "collision", phrase: (n) => `${trk(n, "traccia", "tracce")} con destinazione duplicata` };
  if (msg.startsWith("Il file sorgente")) return { kind: "source", key: `src:${msg}`, phrase: (n) => `${trk(n, "traccia", "tracce")}: ${msg.charAt(0).toLowerCase()}${msg.slice(1)}` };
  return { kind: "other", key: `other:${msg}`, phrase: (n) => `${msg}${n > 1 ? ` (${n} tracce)` : ""}` };
}

function probableCause(kind: CauseKind, album: AlbumSummary | undefined): string {
  switch (kind) {
    case "missing-tag":
      if (!album) return "Il tag è vuoto nei file: completalo a mano o con una pipeline.";
      if (album.provider_id === null) return "Nessun provider assegnato: la pipeline che compila i tag non è stata eseguita.";
      if (album.modified_tracks === 0) return `La pipeline di «${album.provider_name ?? "provider"}» non risulta applicata (nessuna modifica nell'overlay).`;
      return "Il tag resta vuoto anche dopo la pipeline: manca nei file di partenza, completalo a mano.";
    case "corrupt":
      return "Il controllo di integrità (flac -t) ha trovato errori nel file sorgente. Puoi esportarlo comunque con «Forza…», ma la copia avrà gli stessi difetti.";
    case "empty-name":
      return "Il valore contiene solo caratteri non ammessi nei nomi dei file: modifica il tag.";
    case "empty-segment":
      return "Mancano tag usati dal template del percorso: completali o cambia il template nel profilo.";
    case "collision":
      return "Due tracce finirebbero nello stesso file: controlla i numeri di traccia/disco e i titoli.";
    case "source":
      return "Il file sorgente è cambiato dopo il caricamento: riapri il workspace.";
    default:
      return "";
  }
}

/** Blocking errors of a plan grouped by album and probable cause («Night Signals: 6 tracce senza TRACKNUMBER»). */
export function groupPlanErrors(plan: ExportPlan, albums: AlbumSummary[]): ErrorGroup[] {
  const byAlbum = new Map(albums.map((a) => [a.id, a]));
  const groups = new Map<string, ErrorGroup & { tracks: Set<number>; dests: Set<Destination> }>();
  const add = (albumId: number, msg: string, trackId: number | null, dest: Destination, forceable: boolean) => {
    const c = classify(msg);
    const key = `${albumId}|${c.key}`;
    let g = groups.get(key);
    if (!g) {
      const album = byAlbum.get(albumId);
      g = {
        key,
        albumId,
        albumName: album ? albumTitle(album) : (plan.albums[String(albumId)] ?? "Album"),
        kind: c.kind,
        title: "",
        cause: probableCause(c.kind, album),
        trackIds: [],
        destinations: [],
        messages: [],
        hasCover: false,
        forceable: [],
        tracks: new Set(),
        dests: new Set(),
      };
      groups.set(key, g);
    }
    if (trackId === null) g.hasCover = true;
    else {
      g.tracks.add(trackId);
      if (forceable) g.forceable.push(trackId);
    }
    g.dests.add(dest);
    if (g.messages.length < 3 && !g.messages.includes(msg)) g.messages.push(msg);
    (g as { phraseFn?: (n: number) => string }).phraseFn = c.phrase;
  };
  for (const it of plan.items)
    for (const e of it.errors) add(it.album_id, e, it.track_id, it.destination, e.startsWith("File sorgente corrotto") && it.integrity === "corrupt");
  for (const c of plan.covers) for (const e of c.errors) add(c.album_id, e, null, c.destination, false);
  for (const c of [...(plan.extras ?? []), ...(plan.manifests ?? [])]) for (const e of c.errors) add(c.album_id, e, null, c.destination, false);
  const out: ErrorGroup[] = [];
  for (const g of groups.values()) {
    const fn = (g as unknown as { phraseFn: (n: number) => string }).phraseFn;
    const n = g.tracks.size;
    g.trackIds = [...g.tracks];
    g.destinations = (["flac", "mp3", "opus", "flac_lite"] as Destination[]).filter((d) => g.dests.has(d));
    g.forceable = [...new Set(g.forceable)];
    g.title = n > 0 ? fn(n) : g.messages[0] ?? "";
    const { tracks: _t, dests: _d, ...rest } = g;
    void _t;
    void _d;
    out.push(rest);
  }
  const order: CauseKind[] = ["corrupt", "missing-tag", "empty-segment", "empty-name", "collision", "source", "other"];
  return out.sort((a, b) => a.albumName.localeCompare(b.albumName) || order.indexOf(a.kind) - order.indexOf(b.kind));
}

/** Splits «File sorgente corrotto: <flac -t text> (puoi forzare…)» into a short Italian line and the technical text. */
export function splitTechnical(msg: string): { summary: string; detail: string | null } {
  const m = /^File sorgente corrotto: (.*?)( \(puoi forzare l'export della traccia\))?$/.exec(msg);
  if (!m) return { summary: msg, detail: null };
  const raw = m[1] as string;
  const sum = flacSummary(raw);
  return { summary: `File sorgente corrotto${sum && sum !== raw ? `: ${sum}` : ""}${m[2] ?? ""}`, detail: sum && sum !== raw ? raw : sum === raw && raw ? raw : null };
}
