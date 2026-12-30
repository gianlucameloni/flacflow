import type { RuleMode } from "../../api/normalization";
import { useEditionMarkets } from "../EditionMarkets";
import { Spinner } from "../ui/Spinner";
import { ArrowLeftRight, ChevronDown, Columns2, RefreshCw } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import type { AlbumTracks, IntlRelease, OnlineFill, TrackView } from "../../api/types";
import { lookup } from "../../grid/tags";
import { useT } from "../../i18n";
import { albumTitle } from "../../lib";
import { EditionMatch, LocalTrackPreview, RemoteTrackPreview, type EditionComparison } from "../EditionMatch";
import { MatchReasons, releaseFacts, releaseLabel, SOURCE_NAME } from "../intlShared";
import { Alert } from "../ui/Alert";
import { Badge } from "../ui/Badge";
import { Button } from "../ui/Button";

// Reuse active review actions so schema exclusions and "Keep as is" carry over.
export function missingOnlineTags(album: AlbumTracks, required: string[] = []) {
  const tags = new Set(required);
  const dismissed = new Set<string>();
  for (const finding of album.album.findings) {
    if (!finding.key.startsWith("tag_missing:")) continue;
    if (finding.dismissed) {
      dismissed.add(finding.key.slice("tag_missing:".length));
      continue;
    }
    for (const action of finding.action?.secondary ?? []) {
      if (action.type === "review" && action.review_kind === "online_fill" && action.tag) tags.add(action.tag);
    }
  }
  return [...tags].flatMap((tag) => {
    if (tag === "GENRE" || dismissed.has(tag)) return [];
    const n = album.tracks.filter((track) => !lookup(track.tags, tag)?.some((v) => v.trim())).length;
    return n ? [{ tag, n }] : [];
  });
}

// The parent supplies the schema/online-fill intersection and the effective preview tags.
// A rule may introduce a new gap that did not have a finding in the original workspace.
export function requiredOnlineTags(album: AlbumTracks, required: string[]) {
  return missingOnlineTags(album, required).filter(({ tag }) => required.includes(tag));
}

export function shouldConfirmLocal(
  fields: { tag: string; n: number }[],
  accepted: boolean | undefined,
  result?: OnlineFill,
  offline = false,
) {
  if (accepted || offline || (typeof navigator !== "undefined" && navigator.onLine === false)) return false;
  if (result && (!result.release_candidates.length || result.asked?.length === 0)) return false;
  return fields.some((field) => field.n > 0);
}

export function purchaseDate(album: AlbumTracks) {
  for (const tag of ["DATE", "YEAR"]) {
    const values = new Set(
      album.tracks
        .flatMap((tr) => lookup(tr.tags, tag) ?? [])
        .map((v) => v.trim())
        .filter(Boolean),
    );
    if (values.size) return (tag === "YEAR" ? tag + " · " : "") + [...values].join(" / ");
  }
  return "";
}

interface Props {
  required?: string[];
  includeRules?: RuleMode;
  album: AlbumTracks;
  result?: OnlineFill;
  busy: boolean;
  searching: boolean;
  selected: string;
  select: (ref: string) => void;
  lastTerm: string;
  search: (term: string, fresh: boolean) => void;
}

const warning = "text-amber-800 dark:text-amber-300";
const fields = {
  artist: "metadata.artist",
  album: "metadata.titleQuery",
  tracks: "metadata.trackCount",
  id: "metadata.identifier",
} as const;

// Convert supported URLs locally. Neither a signed query nor a private URL belongs in a lookup request.
export function identifier(input: string): string | null {
  const value = input.trim();
  if (!value) return "";
  if (/^(musicbrainz:)?[a-f\d]{8}(?:-[a-f\d]{4}){3}-[a-f\d]{12}$/i.test(value)) return value.toLowerCase();
  if (/^(discogs|itunes):[1-9]\d{0,19}$/i.test(value)) return value.toLowerCase();
  try {
    const u = new URL(value);
    if (u.protocol !== "https:" || u.username || u.password || u.port) return null;
    if (u.hostname === "musicbrainz.org") {
      const match = u.pathname.match(/^\/release\/([a-f\d-]{36})\/?$/i);
      if (match) return identifier(match[1]!);
    }
    if (["discogs.com", "www.discogs.com"].includes(u.hostname)) {
      const match = u.pathname.match(/^\/release\/([1-9]\d{0,19})(?:-[^/]+)?\/?$/);
      if (match) return `discogs:${match[1]}`;
    }
    if (["music.apple.com", "itunes.apple.com"].includes(u.hostname)) {
      const match = u.pathname.match(/^\/(?:[a-z]{2}\/)?album\/(?:[^/]+\/)?(?:id)?([1-9]\d{0,19})\/?$/);
      if (match) return `itunes:${match[1]}`;
    }
  } catch {
    return null;
  }
  return null;
}

function values(track: TrackView, tag: string) {
  return (lookup(track.tags, tag) ?? lookup(track.original_tags, tag) ?? []).map((v) => v.trim()).filter(Boolean);
}

// Offline display only. Never infer a declared total from the number of files.
export function declaredTotal(tracks: TrackView[]): number | null {
  const totals = new Map<number, Set<number>>();
  const discs = new Set<number>();
  for (const track of tracks) {
    const disc = track.disc ?? track.suggested_disc ?? 1;
    const counts = totals.get(disc) ?? new Set<number>();
    totals.set(disc, counts);
    for (const [prefix, set] of [
      ["DISC", discs],
      ["TRACK", counts],
    ] as const) {
      const raw = [
        ...values(track, prefix + "TOTAL"),
        ...values(track, "TOTAL" + prefix + "S"),
        ...values(track, prefix + "NUMBER").map((v) => v.split("/")[1] ?? ""),
      ];
      for (const value of raw) if (/^\d{1,4}$/.test(value) && Number(value)) set.add(Number(value));
    }
  }
  if (!totals.size || discs.size > 1 || (discs.size && !discs.has(totals.size))) return null;
  let total = 0;
  for (let disc = 1; disc <= totals.size; disc++) {
    const counts = totals.get(disc);
    if (counts?.size !== 1) return null;
    total += [...counts][0]!;
  }
  return total;
}

export function automaticReference(result: OnlineFill, count: number): string | null {
  if (!count || result.saved_release || result.unavailable_release || result.errors.length || !result.confirmed) return null;
  if (result.observed_tracks !== count || (result.declared_tracks != null && result.declared_tracks !== count)) return null;
  const full = result.release_candidates.filter((r) => r.confidence === "full");
  const candidate = full[0];
  if (
    !candidate ||
    full.length !== 1 ||
    candidate.id !== result.chosen ||
    candidate.tracks !== count ||
    candidate.verified_tracks !== count ||
    candidate.aligned_tracks !== count
  )
    return null;
  if (candidate.reasons?.some((reason) => reason.endsWith("_conflict") || reason === "ambiguous_edition")) return null;
  return candidate.id;
}

function SearchProgress() {
  const t = useT();
  return <span className="inline-flex items-center gap-2"><Spinner />{t("norm.searchingEditions")}</span>;
}

type SearchFields = Record<keyof typeof fields, string>;

function restoreFields(term: string): SearchFields {
  const values = Object.fromEntries(term.split("|").map(part => {
    const [key, ...rest] = part.split(":");
    return [key, rest.join(":")];
  }));
  const { artist = "", album = "", tracks = "", id = "", store } = values;
  return { artist, album, tracks, id: store && id.startsWith("itunes:")
    ? `https://music.apple.com/${store.toLowerCase()}/album/${id.slice(7)}` : id };
}

export function searchTerm(query: SearchFields) {
  const id = identifier(query.id);
  if (id == null) return null;
  const store = id.startsWith("itunes:") && query.id.trim().startsWith("https:")
    ? new URL(query.id).pathname.match(/^\/([a-z]{2})\/album\//)?.[1]?.toUpperCase() : undefined;
  return Object.entries({ ...query, id, store: store ?? "" })
    .filter(([, value]) => value.trim())
    .map(([key, value]) => key + ":" + value.trim().replaceAll("|", " "))
    .join("|");
}

function ManualSearch({ search, busy, formId, lastTerm, reveal }: Pick<Props, "busy" | "lastTerm"> & {
  formId: string;
  reveal: () => void;
  search: (term: string, command: "advanced" | "retry") => void;
}) {
  const t = useT();
  const [query, setQuery] = useState(() => restoreFields(lastTerm));
  const [invalid, setInvalid] = useState(false);
  const details = useRef<HTMLDetailsElement>(null);
  const showError = () => {
    reveal();
    if (details.current) details.current.open = true;
  };
  return (
    <details ref={details}>
      <summary>{t("metadata.extended")}</summary>
      <form
        id={formId}
        className="mt-2 flex flex-wrap items-end gap-2"
        onInvalid={showError}
        onSubmit={(e) => {
          e.preventDefault();
          const term = searchTerm(query);
          setInvalid(term == null);
          if (term == null) return showError();
          const submitter = (e.nativeEvent as SubmitEvent).submitter;
          search(term, submitter?.getAttribute("name") === "retry" ? "retry" : "advanced");
        }}
      >
        {(Object.keys(fields) as (keyof typeof fields)[]).map((k) => (
          <label className="min-w-32 flex-1" key={k}>
            {t(fields[k])}
            <input
              className="input w-full"
              type={k === "tracks" ? "number" : "text"}
              min={k === "tracks" ? 1 : undefined}
              max={k === "tracks" ? 9999 : undefined}
              aria-invalid={k === "id" && invalid}
              value={query[k]}
              onChange={(e) => {
                if (k === "id") setInvalid(false);
                setQuery({ ...query, [k]: e.target.value });
              }}
            />
          </label>
        ))}
        <Button type="submit" disabled={busy}>
          {t("metadata.lookup")}
        </Button>
        {invalid && <p role="alert">{t("be.edition.invalid_release")}</p>}
      </form>
    </details>
  );
}

function Comparison({
  album,
  declared,
  first,
  includeRules,
  options,
  open,
}: {
  album: AlbumTracks;
  declared: number | null;
  first: IntlRelease;
  includeRules?: RuleMode;
  options: IntlRelease[];
  open: (mode: EditionComparison, other?: string) => void;
}) {
  const t = useT();
  const [showTracks, setShowTracks] = useState(false);
  const [second, setSecond] = useState("");
  const other = options.find((r) => r.id === second && r.id !== first.id);
  const releases = other ? [first, other] : [first];
  const local = (tag: string) => [...new Set(album.tracks.flatMap((track) => values(track, tag)))].join(" / ");
  const rows: [string, string | null, (r: IntlRelease) => string | null][] = [
    [t("metadata.titleQuery"), albumTitle(album.album), (r) => r.title],
    [t("metadata.artist"), album.album.artist, (r) => r.artist],
    [t("edition.releaseDate"), purchaseDate(album), (r) => r.date],
    [t("norm.declared"), declared == null ? null : String(declared), (r) => (r.tracks == null ? null : String(r.tracks))],
    [t("edition.factLabel"), local("LABEL"), (r) => r.label],
    [t("edition.factCatalogNumber"), local("CATALOGNUMBER"), (r) => r.catno],
    [t("edition.factBarcode"), local("BARCODE"), (r) => r.barcode],
  ];
  return (
    <section className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3>{t("norm.compare")}</h3>
        {options.length > 1 && (
          <select
            className="select max-w-full sm:max-w-80"
            aria-label={t("edition.second")}
            value={other?.id ?? ""}
            onChange={(e) => setSecond(e.target.value)}
          >
            <option value="">{t("norm.compareTwo")}</option>
            {options
              .filter((r) => r.id !== first.id)
              .map((r) => (
                <option key={r.id} value={r.id}>
                  {releaseLabel(r, true)} · {r.id}
                </option>
              ))}
          </select>
        )}
      </div>
      <div className="norm-table" role="region" aria-label={t("edition.details")} tabIndex={0}>
        <table data-testid="norm-comparison">
          <thead>
            <tr>
              <th scope="col">{t("norm.field")}</th>
              <th scope="col">{t("norm.purchase")}</th>
              {releases.map((r) => (
                <th scope="col" key={r.id}>
                  {SOURCE_NAME[r.source]}
                  <small>{r.id.split(":")[1]}</small>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map(([name, value, get]) => (
              <tr key={name}>
                <th scope="row">{name}</th>
                <td>{value || "—"}</td>
                {releases.map((r) => {
                  const remote = get(r);
                  const same = value && remote && value.normalize() === remote.normalize();
                  return (
                    <td key={r.id} className={same ? "norm-ok" : ""}>
                      {remote || "—"}
                      {same && " ✓"}
                    </td>
                  );
                })}
              </tr>
            ))}
            {showTracks && (
              <tr>
                <th scope="row" className="align-top!">{t("edition.tracklist")}</th>
                <td className="align-top!"><LocalTrackPreview album={album} /></td>
                {releases.map((r) => (
                  <td key={r.id} className="align-top!">
                    <RemoteTrackPreview albumId={album.album.id} release={r} includeRules={includeRules} />
                  </td>
                ))}
              </tr>
            )}
          </tbody>
        </table>
      </div>
      {releases.some((r) => r.source === "itunes") && <small>{t("norm.regional")}</small>}
      <Button size="sm" aria-expanded={showTracks} onClick={() => setShowTracks(!showTracks)}>
        {t("edition.tracklist")}
      </Button>
      {other && (
        <Button className="ml-2" size="sm" onClick={() => open("online", other.id)}>
          {t("norm.compareTwo")}
        </Button>
      )}
    </section>
  );
}

export function Identify({ album, result, busy, searching, selected, select, search, lastTerm, required, includeRules }: Props) {
  const t = useT();
  const [comparison, setComparison] = useState<{ mode: EditionComparison; other?: string }>();
  const opener = useRef<HTMLElement | null>(null);
  const explicit = useRef(false);
  const automatic = useRef(false);
  const local = selected === "none";
  const [expanded, setExpanded] = useState(false);
  const panelId = useId();
  const formId = useId();
  const [automaticSearch, resetFields] = useState(0);
  const { preferences, feedback, list: options, editing } = useEditionMarkets(
    result?.release_candidates, selected, { applied: result?.edition_markets, busy });
  const showOptions = expanded || editing;
  const matched = options.find((r) => r.id === selected);
  const missing = !result && !busy && selected === "none" ? missingOnlineTags(album, required) : [];
  const a = album.album;
  const count = album.tracks.length;
  const declared = result ? (result.declared_tracks ?? null) : declaredTotal(album.tracks);
  const partial = declared != null && declared !== count;
  const single = count === 1 ? album.tracks[0] : undefined;
  const proposed = options.find((r) => r.id === result?.chosen && r.confidence === "full");
  // Only a user-initiated automatic lookup can suggest a default. Explicit choices win over late results.
  useEffect(() => {
    if (!automatic.current || busy || !result) return;
    automatic.current = false;
    if (explicit.current || selected !== "") return;
    const candidate = automaticReference(result, count);
    if (candidate && options.some(r => r.id === candidate)) select(candidate);
  }, [busy, count, result, select, selected, options]);

  const choose = (ref: string) => {
    explicit.current = true;
    select(ref);
  };
  const [origin, setOrigin] = useState<"online" | "retry" | "advanced">("online");
  const searchingOnline = searching && origin !== "retry";
  const refreshing = searching && origin === "retry";
  const toggle = useRef<HTMLButtonElement>(null);
  const lookup = (term: string, command: typeof origin) => {
    if (command === "advanced") toggle.current?.focus();
    if (command === "online") resetFields(previous => previous + 1);
    setOrigin(command);
    explicit.current = false;
    automatic.current = !term;
    select("");
    setExpanded(false);
    search(term, command !== "online");
  };
  const open = (mode: EditionComparison, other?: string) => {
    opener.current = document.activeElement as HTMLElement;
    setComparison({ mode, other });
  };
  const close = () => {
    setComparison(undefined);
    requestAnimationFrame(() => opener.current?.focus());
  };
  const purchase = (
    <div className="norm-card space-y-1" data-active={selected === "none"}>
      <small>{[t("norm.purchase"), a.provider_name, t.msg(a.source_summary)].filter(Boolean).join(" · ")}</small>
      <strong>{albumTitle(a)}</strong>
      <span>
        {[a.artist, purchaseDate(album)]
          .filter(Boolean)
          .map((v) => " · " + v)
          .join("")}
      </span>
      <p>{declared == null ? t("edition.localTracks", { n: count }) : t("metadata.counts", { observed: count, declared })}</p>
      {single && (
        <small>
          {[values(single, "TRACKNUMBER")[0], values(single, "TITLE")[0], values(single, "ISRC")[0]]
            .filter(Boolean)
            .join(" · ")}
        </small>
      )}
      {result?.barcode && <small>{t("intlReview.barcode", { code: result.barcode })}</small>}
      {partial && <p className={warning}>{t("norm.partial", { count, total: declared })}</p>}
    </div>
  );

  const other = options.find((r) => r.id === comparison?.other);
  const candidates = matched && other ? [matched, other, ...options.filter((r) => r !== matched && r !== other)] : options;
  return (
    <>
      {purchase}
      {comparison && options.length > 0 && (
        <EditionMatch
          includeRules={includeRules}
          albumId={a.id}
          comparison={comparison.mode}
          candidates={candidates}
          matched={matched ?? proposed}
          confirmed={!!matched && matched.id === result?.saved_release}
          workspace={album}
          workspaceError={undefined}
          onChoose={(id) => {
            choose(id);
            close();
          }}
          onClose={close}
        />
      )}
      <div hidden={!!comparison && options.length > 0} className="space-y-4">
        {missing.length > 0 && (
          <Alert
            tone="warn"
            data-testid="norm-missing"
            id="norm-missing"
            title={t("norm.missingOnline", {
              fields: missing.map(({ tag, n }) => tag + " (" + t("count.track", { n }) + ")").join(" · "),
            })}
          >
            {t("norm.suggestLookup")}
          </Alert>
        )}
        <span className="sr-only" role="status">{searching ? t("norm.searchingEditions") : ""}</span>
        <fieldset className="flex flex-wrap items-center gap-2">
          <legend className="sr-only">{t("norm.referenceMode")}</legend>
          <label className="norm-card flex cursor-pointer items-center gap-2" data-active={local}>
            <input type="radio" name="norm-reference" data-testid="norm-use-local" checked={local}
              onChange={() => choose("none")} />
            {t("norm.local")}
          </label>
          <div className="norm-card norm-online flex min-w-0 items-stretch" data-active={!local}>
            <label className={`flex min-w-0 items-center gap-2 p-4 ${editing || (local && searching) ? "cursor-not-allowed" : "cursor-pointer"}`}>
              <input type="radio" name="norm-reference" data-testid="norm-lookup" checked={!local}
                disabled={editing || (local && searching)} aria-describedby={missing.length ? "norm-missing" : undefined}
                onChange={() => lookup("", "online")} />
              {searchingOnline ? <SearchProgress /> : t("metadata.lookup")}
            </label>
            <Button ref={toggle} icon={ChevronDown} iconOnly label={t("markets.options")} data-testid="norm-search-options"
              aria-expanded={showOptions} aria-controls={panelId} disabled={editing} onClick={() => setExpanded(!expanded)} />
          </div>
        </fieldset>
        <div id={panelId} hidden={!showOptions} className="norm-card max-w-2xl space-y-3">
          {preferences}
          <div className="border-t border-current/15 pt-3">
            <ManualSearch key={automaticSearch} formId={formId} lastTerm={lastTerm} busy={busy || editing}
              search={lookup} reveal={() => setExpanded(true)} />
          </div>
        </div>
        {(!local || !!options.length) && !searchingOnline && (
          <section className="space-y-3 border-t border-current/15 pt-4">
            <h3>{t("norm.onlineEditions")}</h3>
            {result?.asked?.length ? <small>{t("norm.source")} · {result.asked.join(" · ")}</small> : null}
            <div className="norm-results flex flex-wrap items-center gap-2">
              {!local && <Button data-testid="norm-search-retry" disabled={busy || editing} type="submit" form={formId} name="retry">
                <RefreshCw size={18} aria-hidden className={refreshing ? "animate-spin motion-reduce:animate-none" : ""} />
                {refreshing ? t("norm.searchingEditions") : t("norm.retry")}
              </Button>}
              {!!options.length && <div className="ml-auto flex max-w-full flex-wrap gap-2">
                <Button onClick={() => open("workspace")}><ArrowLeftRight size={18} aria-hidden />{t("norm.compare")}</Button>
                {options.length > 1 && <Button onClick={() => open("online")}><Columns2 size={18} aria-hidden />{t("norm.compareTwo")}</Button>}
              </div>}
            </div>
          </section>
        )}
        {feedback}
        {result && !options.length && !busy && !result.errors.length && <p role="status">{t("norm.noMatch")}</p>}
        {result && !busy && selected && !matched && (
          <p className={warning} role="status">
            {t("metadata.draft")} · {selected} · {t("edition.chosenUnavailable")}
          </p>
        )}
        {!busy && !selected && !!options.length && <p role="status">{t("norm.chooseEdition")}</p>}
        {matched && <Comparison includeRules={includeRules} album={album} declared={declared} first={matched} options={options} open={open} />}
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {options.map((r) => {
            const active = r.id === selected;
            const suggested = r === proposed && !partial;
            return (
              <div key={r.id} className="norm-card space-y-2" data-active={active}>
                <button
                  type="button"
                  className="block w-full text-left"
                  aria-pressed={active}
                  onClick={() => choose(r.id)}
                  data-testid="norm-candidate"
                >
                  <span className="flex flex-wrap items-center justify-between gap-1">
                    <span>
                      {active ? "◉ " : "○ "}
                      {SOURCE_NAME[r.source]}
                    </span>
                    {active && (
                      <Badge tone="accent">{t(r.id === result?.saved_release ? "metadata.saved" : "metadata.draft")}</Badge>
                    )}
                    {suggested && <Badge tone="info">{t("metadata.identified")}</Badge>}
                  </span>
                  <strong className="mt-2 block">{r.title}</strong>
                  <small>{[r.artist, r.date].filter(Boolean).join(" · ")}</small>
                  {r.tracks == null ? (
                    <small>{t("intlReview.trackCountUnknown")}</small>
                  ) : (
                    <span className={count === r.tracks && !partial ? "norm-ok" : warning}>
                      {t("count.track", { n: r.tracks })}
                    </span>
                  )}
                  <small>{releaseFacts(r).join(" · ")}</small>
                  {r.aligned_tracks != null && (
                    <small>
                      {r.verified_tracks == null
                        ? t("norm.aligned", { n: r.aligned_tracks, total: count })
                        : t("metadata.verified", { aligned: r.aligned_tracks, verified: r.verified_tracks })}
                    </small>
                  )}
                  {r.date && r.date_checked && !r.date_matches && <small className={warning}>{t("norm.dateConflict")}</small>}
                  <small className={suggested ? "norm-ok" : warning}>{t(suggested ? "norm.compatible" : "norm.check")}</small>
                  {r.source !== "discogs" && (
                    <small>
                      {t("edition.releaseId")} · {r.id.split(":")[1]}
                    </small>
                  )}
                </button>
                <CandidateTracks albumId={a.id} release={r} includeRules={includeRules} />
                <MatchReasons reasons={r.reasons} />
              </div>
            );
          })}
        </div>
      </div>
    </>
  );
}

function CandidateTracks({ albumId, release, includeRules }: {
  albumId: number;
  release: IntlRelease;
  includeRules?: RuleMode;
}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  return (
    <details onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary className="cursor-pointer text-sm font-medium">{t("edition.remoteTracks")}</summary>
      {open && <RemoteTrackPreview albumId={albumId} release={release} includeRules={includeRules} />}
    </details>
  );
}
