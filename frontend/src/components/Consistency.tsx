import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useMemo, useState } from "react";
import { api } from "../api/client";
import { consistencyChecks, type CheckGroup, type CheckIssue, type CheckPolicy, type CheckState, type ConsistencyOptions, type ConsistencyReport } from "../api/types";
import { fmtDateTime, ruleFieldLabel, ruleTypeLabel } from "../lib";
import { labelMap, useT } from "../i18n";
import { SECTION_LABEL, type SectionId } from "../pages/settingsSections";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";

const labels = labelMap("cons");
const states = ["partial", "different", "review", "unknown", "error", "ok"] as const;
const tone = { partial: "neutral", different: "error", review: "warn", error: "error", unknown: "neutral", ok: "ok" } as const;

function Source({ section, focus, title }: { section: SectionId; focus?: string; title?: string }) {
  const t = useT();
  const tab = ["profiles", "encoders", "names"].includes(section) ? "export" : "albums";
  return <Link className="link" to="/settings" search={{ tab, section, focus }}>{title ?? t(SECTION_LABEL[section])}</Link>;
}

function Destination({ policy, id }: { policy: CheckPolicy; id: string }) {
  const t = useT();
  const d = policy.destinations[id];
  const ext = id === "aac" || id === "alac" ? "m4a" : id;
  if (!d) return <>{id}</>;
  return <span>{t("cons.profileLabel")} <Source section="profiles" focus={`${d.profile_id}-${ext}`} title={d.profile} /> · {id === "flac_lite" ? t("cons.lite") : d.codec.toUpperCase()}</span>;
}

function Rules({ policy }: { policy: CheckPolicy }) {
  const t = useT();
  const has = (key: CheckGroup) => policy.checks.includes(key);
  return <details className="text-sm wrap-anywhere">
    <summary className="cursor-pointer font-medium">{t("cons.rules")}</summary>
    <div className="mt-3 space-y-3">
      <p>{t("cons.limits")} {t("cons.unmatched")}</p>
      <p>{policy.checks.map(k => labels[k]).join(" · ")}</p>
      {policy.rules.map(r => {
        const group = ["normalize_unicode", "pad_numbers", "canonicalize_genres"].includes(r.type) ? "formats" : r.type === "check_required" ? "required" : r.type === "check_consistency" ? "album" : "extra";
        if (!has(group)) return null;
        const name = ruleTypeLabel({ type: r.type, label: r.type });
        return <div key={r.id ?? r.type}>
          {r.id ? <Source section="rules" focus={String(r.id)} title={name} /> : <strong>{name} · {t("cons.default")}</strong>}
          {r.from_schema && <> · <Source section="tags" /></>}
          {Object.entries(r).map(([field, value]) => {
            if (["type", "id", "from_schema", "recommended"].includes(field) || (Array.isArray(value) && !value.length)) return null;
            return <div key={field} className="text-xs">
              {ruleFieldLabel(r.type, { name: field, label: field })} · {typeof value === "boolean" ? t(value ? "common.yes" : "common.no") : Array.isArray(value) ? value.join(", ") : String(value)}
            </div>;
          })}
          {!!r.recommended?.length && <div>{t("cons.recommended")} · {r.recommended.join(", ")}</div>}
        </div>;
      })}
      {has("formats") && <p><Source section="formats" /> · {t("cons.precision")} · {labels[policy.precision] ?? policy.precision}</p>}
      {has("paths") && <p><Source section="names" /> · {policy.intl_format}</p>}
      {has("covers") && <p><Source section="checks" /> · {t("cons.min", { n: policy.cover_min })}</p>}
      {Object.entries(policy.destinations).map(([id, d]) => d.enabled && <div className="border-t border-zinc-500/25 pt-2" key={id}>
        <Destination policy={policy} id={id} />
        {d.encoder && <> · <Source section="encoders" focus={String(d.encoder_id)} title={d.encoder} />{t("artistOut.idVersion", { version: d.id3 ?? "—" })}</>}
        {has("paths") && <p className="font-mono text-xs">{d.base} / {d.template}</p>}
        {has("artists") && <p>{t(`artistOut.${d.artist_mode}`)} {d.artist_separator && JSON.stringify(d.artist_separator)}</p>}
        {has("extra") && <p>{t("cons.intl")} · {labels[d.intl_titles] ?? d.intl_titles}</p>}
        {has("covers") && <p>{labels.covers} · {d.cover.mode === "source" ? t("cons.original") : `≤ ${d.cover.max_px} px`} {d.folder_cover ? t("cons.external") : ""}</p>}
        {has("gain") && <p>{labels.gain} · {d.replaygain === "album" ? t("player.replayGainAlbum") : labels[d.replaygain]}</p>}
      </div>)}
    </div>
  </details>;
}

export function ConsistencyForm({ path, running }: { path: string; running: boolean }) {
  const t = useT();
  const qc = useQueryClient();
  const profiles = useQuery({ queryKey: ["export-profiles"], queryFn: api.exportProfiles });
  const [id, select] = useState<number>();
  const [flac, setFlac] = useState<ConsistencyOptions["flac"]>("auto");
  const [checks, choose] = useState<CheckGroup[]>([...consistencyChecks]);
  const profile = profiles.data?.find(p => p.id === id) ?? profiles.data?.[0];
  const [overrides, setOverrides] = useState<Record<string, number>>({});
  const flacProfile = profiles.data?.find(p => p.id === overrides.flac) ?? profile;
  const options = { profile_id: profile?.id ?? 0, flac, checks, overrides };
  const preview = useQuery({ queryKey: ["check-policy", options], queryFn: () => api.checkPolicy(options), enabled: !!profile && !!checks.length, staleTime: 0 });
  const start = useMutation({
    mutationFn: () => api.checkConsistency(path, options, preview.data!.token),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["folder-check"] });
    },
    onError: () => void preview.refetch(),
  });
  const error = start.error ?? profiles.error ?? preview.error;
  return <fieldset hidden={running} disabled={start.isPending || running} className="min-w-0 space-y-3 text-sm" data-testid="consistency-form">
    <div className="flex flex-wrap gap-3">
      <label className="min-w-0">{t("cons.profile")}
        <select className="select block max-w-full" value={profile?.id ?? ""} onChange={e => { select(Number(e.target.value)); setFlac("auto"); setOverrides({}); }}>
          {profiles.data?.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
      </label>
      {flacProfile?.flac.enabled && flacProfile.flac_lite.enabled && <label>{t("cons.flac")}
        <select className="select block" value={flac} onChange={e => setFlac(e.target.value as ConsistencyOptions["flac"])}>
          <option value="auto">{t("cons.auto")}</option><option value="flac">FLAC</option><option value="flac_lite">{t("cons.lite")}</option>
        </select>
      </label>}
    </div>
    {profiles.data && profiles.data.length > 1 && <details>
      <summary className="cursor-pointer font-medium">{t("cons.override")}</summary>
      <div className="mt-2 grid gap-2 sm:grid-cols-2">
        {(["flac", "mp3", "opus", "aac", "alac"] as const).map(codec => {
          const candidates = profiles.data.filter(other => codec === "flac" ? other.flac.enabled || other.flac_lite.enabled :
            codec === "mp3" ? other.mp3.enabled : other.opus.enabled && other.opus.codec === codec);
          return candidates.length > 0 && <label key={codec} className="min-w-0">{codec.toUpperCase()}
            <select className="select block max-w-full" value={overrides[codec] ?? ""} onChange={e => {
              const next = { ...overrides };
              if (e.target.value) next[codec] = Number(e.target.value);
              else delete next[codec];
              if (codec === "flac") setFlac("auto");
              setOverrides(next);
            }}>
              <option value="">{t("cons.profile")}</option>
              {candidates.map(other => <option key={other.id} value={other.id}>{other.name}</option>)}
            </select>
          </label>;
        })}
      </div>
    </details>}
    {!profile && !profiles.isPending && <Source section="profiles" />}
    <div className="grid gap-2 sm:grid-cols-2">
      {consistencyChecks.map(key => <label key={key} className="flex items-center gap-2">
        <input type="checkbox" checked={checks.includes(key)} onChange={e => choose(e.target.checked ? [...checks, key] : checks.filter(k => k !== key))} />
        {labels[key]}
      </label>)}
    </div>
    {preview.data && <Rules policy={preview.data.policy} />}
    {error && <Alert tone="error">{error.message}</Alert>}
    <Button variant="primary" data-testid="consistency-start" disabled={!path || !preview.data || preview.isFetching || !checks.length}
      onClick={() => start.mutate()}>{t("tools.startCheck")}</Button>
  </fieldset>;
}

function valueText(value: unknown): string {
  if (value == null) return "—";
  if (Array.isArray(value)) return value.length ? value.map(v => typeof v === "object" && v?.message ? v.message : JSON.stringify(v)).join(" · ") : "∅";
  return typeof value === "string" ? value : JSON.stringify(value);
}

function Finding({ issue, policy, destination }: { issue: CheckIssue; policy: CheckPolicy; destination: string }) {
  const t = useT();
  const { group, key, actual, expected, state, rule } = issue;
  const source = rule ? "rules" : group === "formats" ? "formats" : group === "required" || group === "album" ? "tags" : null;
  const origin = policy.rules.find(r => rule && r.id === rule);
  const known = (group === "extra" || group === "required" || group === "covers" || group === "album" || key === "collision") && typeof expected === "string" && ["unlisted", "tags", "recommended", "tag_whitelist", "tag_blacklist", "omitted", "unique", "cover"].includes(expected);
  return <div className="space-y-1 border-t border-zinc-500/25 py-2 text-sm">
    <div className="flex flex-wrap items-center gap-2"><Badge tone={tone[state]}>{labels[state]}</Badge>
      <strong>{labels[group]} · {labels[key] ?? key}</strong>
    </div>
    <p>{t("cons.actual")} · <code>{actual == null ? t("cons.missing") : Array.isArray(actual) && actual.every(v => typeof v === "string" && !v.trim()) ? t("cons.empty") : valueText(actual)}</code></p>
    {group !== "read" && <p>{group === "album" && Array.isArray(expected) ? t("cons.variants") : t("cons.expected")} · <code>{known ? labels[String(expected)] : valueText(expected)}</code></p>}
    {state === "unknown" && <p>{group === "artists" ? t("cons.unsplit") : t("cons.insufficient")}</p>}
    {source ? <Source section={source} focus={rule ? String(rule) : undefined} title={origin ? ruleTypeLabel({ type: origin.type, label: origin.type }) : undefined} /> :
      destination && <Destination policy={policy} id={destination} />}
    {origin?.from_schema && <> · <Source section="tags" /></>}
    {group === "covers" && <> · <Source section="checks" /></>}
    {group === "paths" && <> · <Source section="names" /></>}
    {key === "ID3" && <> · <Source section="encoders" focus={String(policy.destinations.mp3?.encoder_id)} /></>}
  </div>;
}

export function Comparison({ report }: { report: ConsistencyReport }) {
  const t = useT();
  const [status, setStatus] = useState("issues");
  const [format, setFormat] = useState("");
  const [group, setGroup] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);
  const { files, policy } = report;
  const summary = useMemo(() => {
    const counts: Record<CheckState, number> = { ok: 0, review: 0, different: 0, error: 0, unknown: 0, partial: 0 };
    const formats = new Map<string, Record<CheckState, number>>();
    const checked = new Map<CheckGroup, number>();
    const groups = new Map<string, number>();
    const albums = new Set<string>();
    const flagged = new Map<string, number>();
    for (const f of files) {
      counts[f.status]++;
      const byStatus = formats.get(f.format) ?? { ok: 0, review: 0, different: 0, error: 0, unknown: 0, partial: 0 };
      byStatus[f.status]++;
      formats.set(f.format, byStatus);
      for (const key of policy.checks) {
        if (!f.skipped.includes(key) && !f.issues.some(i => i.group === key && (i.state === "unknown" || i.state === "error"))) checked.set(key, (checked.get(key) ?? 0) + 1);
      }
      if (f.album) albums.add(f.album);
      for (const key of new Set(f.issues.map(i => i.group))) flagged.set(key, (flagged.get(key) ?? 0) + 1);
      for (const key of new Set(f.issues.map(i => i.group + " · " + i.key))) groups.set(key, (groups.get(key) ?? 0) + 1);
    }
    return { counts, formats, checked, groups, flagged, albums: albums.size };
  }, [files, policy]);
  const filtered = useMemo(() => files.filter(f =>
    (!format || f.format === format) && (!search || f.path.toLowerCase().includes(search.toLowerCase())) &&
    (!status || (status === "issues" ? f.status !== "ok" : f.status === status || f.issues.some(i => i.state === status))) &&
    (!group || f.issues.some(i => i.group + " · " + i.key === group))
  ), [files, format, group, search, status]);
  const size = 40;
  return <section className="card min-w-0 space-y-3 p-4 wrap-anywhere" data-testid="consistency-report">
    <h2 className="text-base font-semibold">{t("cons.title")} · {policy.profile}</h2>
    <p className="text-sm">{fmtDateTime(report.started_at)} · {report.folder}</p>
    {report.error ? <Alert tone="error">{t.msg(report.error)}</Alert> : report.cancelled ? <Alert tone="warn">{t("cons.cancelled")}</Alert> :
    <>
      <div className="flex flex-wrap items-baseline gap-3">
        <strong className="text-xl tabular-nums">{files.length ? Math.round(summary.counts.ok * 1000 / files.length) / 10 : 0}%</strong>
        <span>{t("cons.result")} · {t("count.track", { n: files.length })} · {t("cons.folders")} {summary.albums}</span>
      </div>
      <div className="flex flex-wrap gap-2">
        {states.map(s => <Badge key={s} tone={tone[s]}>{labels[s]} · {summary.counts[s]}</Badge>)}
      </div>
      <p className="text-xs opacity-80">{t("cons.counts")}</p>
      {!!summary.flagged.size && <div>
        <h3 className="mb-1 text-sm font-semibold">{t("cons.ruleSummary")}</h3>
        <ul className="grid gap-x-6 text-sm sm:grid-cols-2">
          {[...summary.flagged].sort((a, b) => b[1] - a[1]).map(([category, n]) => <li key={category} className="flex items-center justify-between gap-2 border-b border-zinc-500/20 py-1">
            <span>{labels[category]}</span><strong className="tabular-nums">{n}</strong>
          </li>)}
        </ul>
      </div>}
      <details className="text-sm">
        <summary className="cursor-pointer font-medium">{t("cons.summary")}</summary>
        {[...summary.formats].map(([key, counts]) => <div key={key} className="my-2 flex flex-wrap gap-2"><strong>{key.toUpperCase()}</strong>
          {states.map(s => <Badge key={s} tone={tone[s]}>{labels[s]} · {counts[s]}</Badge>)}</div>)}
        <h3 className="my-2 font-semibold">{t("cons.checked")}</h3>
        {policy.checks.map(k => <div key={k}>{labels[k]} · {summary.checked.get(k) ?? 0} / {files.length}</div>)}
      </details>
      <Rules policy={policy} />
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <a className="link" href={`api/folder-check/report?download=true&report_id=${encodeURIComponent(report.started_at)}`} download>{t("cons.json")}</a>
        <a className="link" href={`api/folder-check/report?csv=true&report_id=${encodeURIComponent(report.started_at)}`} download>{t("cons.csv")}</a>
      </div>
      <div className="flex flex-wrap gap-2 text-sm" onChange={() => setPage(0)}>
        <select className="select max-w-full" value={status} aria-label={t("cons.status")} onChange={e => setStatus(e.target.value)}>
          <option value="issues">{t("cons.issues")}</option><option value="">{t("cons.all")}</option>
          {states.map(s => <option key={s} value={s}>{labels[s]}</option>)}
        </select>
        <select className="select max-w-full" value={format} aria-label={t("cons.codecs")} onChange={e => setFormat(e.target.value)}>
          <option value="">{t("cons.codecs")}</option>
          {[...summary.formats].map(([key, counts]) => <option key={key} value={key}>{key.toUpperCase()} · {Object.values(counts).reduce((a,b) => a+b, 0)}</option>)}
        </select>
        <select className="select max-w-full" value={group} aria-label={t("cons.allRules")} onChange={e => setGroup(e.target.value)}>
          <option value="">{t("cons.allRules")}</option>
          {[...summary.groups].map(([key, n]) => {
            const [g, field] = key.split(" · ");
            return <option key={key} value={key}>{labels[g!]} · {labels[field!] ?? field} ({n})</option>;
          })}
        </select>
        <input type="search" className="input min-w-0 flex-1 basis-44" value={search} aria-label={t("cons.search")} placeholder={t("cons.search")} onChange={e => setSearch(e.target.value)} />
      </div>
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span>{t("count.track", { n: filtered.length })}</span>
        {filtered.length > size && <>
          <Button size="sm" disabled={!page} onClick={() => setPage(page - 1)}>{t("cons.prev")}</Button>
          {page + 1} / {Math.ceil(filtered.length / size)}
          <Button size="sm" disabled={(page + 1) * size >= filtered.length} onClick={() => setPage(page + 1)}>{t("cons.next")}</Button>
        </>}
      </div>
      {filtered.slice(page * size, (page + 1) * size).map((f, index, list) => <div key={f.path}>
        {f.album && list[index - 1]?.album !== f.album && <h3 className="mb-1 text-sm font-semibold">{f.album === "." ? report.folder.split(/[\\/]/).at(-1) : f.album}</h3>}
        <details data-testid="compared-file" className="text-sm">
          <summary className="cursor-pointer py-1"><Badge tone={tone[f.status]}>{labels[f.status]}</Badge> {f.path} · {f.id3 ? "ID3v" + f.id3 : f.format.toUpperCase()}</summary>
          {f.destination && <Destination policy={policy} id={f.destination} />}
          {!!f.skipped.length && <p>{t("cons.partial")} · {f.skipped.map(k => labels[k]).join(", ")}</p>}
          {f.id3 === "2.4" && Object.values(f.credits ?? {}).some(v => v.length > 1) && <p className="text-xs">{t("cons.nul")}</p>}
          {Object.entries(f.credits ?? {}).map(([k, values]) => <div key={k} className="font-mono text-xs">{k} · {valueText(values)} ({values.length})</div>)}
          {f.issues.map((issue, i) => <Finding key={i} issue={issue} policy={policy} destination={f.destination} />)}
        </details>
      </div>)}
    </>}
  </section>;
}
