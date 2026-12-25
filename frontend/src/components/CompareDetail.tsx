import { AlertTriangle, ArrowUp, Check, X } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import type { CmpCoverSide, CmpFormatRow, CmpSpectrum, CmpTagRow, CompareAudioAxis, CompareItem } from "../api/types";
import { Badge, type Tone } from "./ui/Badge";
import { TabPanel, Tabs } from "./ui/Tabs";
import { labelMap, msgText, translate, useT, type MessageKey, type MsgText, type TFn } from "../i18n";

const TABS = ["format", "tags", "cover", "audio"] as const;
type Tab = (typeof TABS)[number];

// values, labels and units of the format rows may be backend messages ({code, params, message})
const fmtVal = (v: unknown, unit: MsgText = ""): string => {
  if (v === null || v === undefined) return "—";
  if (typeof v === "boolean") return v ? translate("common.yes") : translate("common.no");
  const text = typeof v === "object" ? msgText(v as MsgText) : String(v);
  const u = msgText(unit);
  return u ? `${text} ${u}` : text;
};
const num = (v: number | null | undefined, d = 2, unit = "") => (v === null || v === undefined ? "—" : `${v.toFixed(d)}${unit}`);
const signed = (v: number | null | undefined, d = 2, unit = "") => (v === null || v === undefined ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(d)}${unit}`);

const yn = (t: TFn, v: unknown) => (v ? t("common.yes") : t("common.no"));
const DIFF_CLS = "bg-red-50 dark:bg-red-950/30";
const INFO_CLS = "bg-amber-50 dark:bg-amber-950/20";

/** Audio axis of the verdict: better / same (within the tolerances) / different. */
export function AudioBadge({ kind }: { kind: CompareAudioAxis }) {
  const t = useT();
  const tone: Tone = kind === "better" || kind === "same" ? "ok" : "error";
  const Icon = kind === "better" ? ArrowUp : kind === "same" ? Check : X;
  const text = { better: t("compare.axisBetter"), same: t("compare.axisSame"), different: t("compare.axisDifferent"), error: t("common.error") }[kind];
  return (
    <Badge tone={kind === "same" ? "neutral" : tone} data-audio={kind}>
      <Icon size={12} aria-hidden className={kind === "same" ? "text-green-600 dark:text-green-400" : undefined} />
      {text}
    </Badge>
  );
}

/** Metadata axis: tags, cover and ID3 version equal or not. */
export function MetadataBadge({ kind }: { kind: "same" | "different" | null }) {
  const t = useT();
  if (kind === null) return <span className="text-zinc-400">—</span>;
  return (
    <Badge tone={kind === "same" ? "neutral" : "warn"} data-metadata={kind}>
      {kind === "same" ? <Check size={12} aria-hidden className="text-green-600 dark:text-green-400" /> : <AlertTriangle size={12} aria-hidden />}
      {kind === "same" ? t("compare.axisSame") : t("compare.axisDifferent")}
    </Badge>
  );
}

function FormatTab({ rows }: { rows: CmpFormatRow[] }) {
  const t = useT();
  return (
    <table className="w-full text-sm" data-testid="cmp-format">
      <thead className="text-left text-xs uppercase text-zinc-500 dark:text-zinc-400">
        <tr>
          <th className="px-2 py-1">{t("compare.item")}</th>
          <th className="px-2 py-1">{t("compare.reference")}</th>
          <th className="px-2 py-1">FlacFlow</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.key} className={`border-t border-zinc-100 dark:border-zinc-800 ${r.status === "different" ? (r.severity === "critical" ? DIFF_CLS : INFO_CLS) : ""}`} data-diff={r.status === "different" ? r.severity : undefined}>
            <td className="px-2 py-1 text-zinc-600 dark:text-zinc-400">
              {t.msg(r.label)}
              {r.status === "different" && r.severity === "critical" && <span className="ml-2 text-xs text-red-700 dark:text-red-400">{t("compare.affectsTheAudio")}</span>}
            </td>
            <td className="px-2 py-1 font-mono text-xs">{fmtVal(r.ref, r.unit)}</td>
            <td className="px-2 py-1 font-mono text-xs">{fmtVal(r.ours, r.unit)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

const TAG_LABEL = labelMap<CmpTagRow["status"]>("cmpTag");
const TAG_CLS: Record<CmpTagRow["status"], string> = {
  equal: "text-zinc-500 dark:text-zinc-400",
  equivalent: "text-sky-700 dark:text-sky-300",
  different: "font-semibold text-red-700 dark:text-red-300",
  only_ref: "font-semibold text-amber-700 dark:text-amber-300",
  only_ours: "font-semibold text-amber-700 dark:text-amber-300",
};

function TagsTab({ tags }: { tags: CompareItem["tags"] }) {
  const t = useT();
  const [onlyDiff, setOnlyDiff] = useState(false);
  const rows: CmpTagRow[] = tags.rows;
  const shown = onlyDiff ? rows.filter((r) => r.status !== "equal") : rows;
  return (
    <div className="space-y-2" data-testid="cmp-tags">
      <p className="text-xs text-zinc-600 dark:text-zinc-400">
        {t.rich("compare.tagsSummary", {
          refVersion: <b>{tags.ref.version ?? "—"}</b>,
          oursVersion: <b>{tags.ours.version ?? "—"}</b>,
          refId3v1: yn(t, tags.ref.id3v1),
          oursId3v1: yn(t, tags.ours.id3v1),
          refApe: yn(t, tags.ref.apev2),
          oursApe: yn(t, tags.ours.apev2),
          refEnc: tags.encodings.ref.join(", ") || "—",
          oursEnc: tags.encodings.ours.join(", ") || "—",
        })}
      </p>
      <label className="flex items-center gap-2 text-xs">
        <input type="checkbox" checked={onlyDiff} onChange={(e) => setOnlyDiff(e.target.checked)} /> {t("compare.differencesOnly")}
      </label>
      <table className="w-full text-sm">
        <thead className="text-left text-xs uppercase text-zinc-500 dark:text-zinc-400">
          <tr>
            <th className="px-2 py-1">{t("compare.frameField")}</th>
            <th className="px-2 py-1">{t("compare.reference")}</th>
            <th className="px-2 py-1">FlacFlow</th>
            <th className="px-2 py-1">{t("compare.result")}</th>
          </tr>
        </thead>
        <tbody>
          {shown.map((r) => (
            <tr key={r.key} className={`border-t border-zinc-100 dark:border-zinc-800 ${r.status === "different" ? DIFF_CLS : r.status.startsWith("only") ? INFO_CLS : ""}`} data-tag-status={r.status}>
              <td className="px-2 py-1 font-mono text-xs">{r.key}</td>
              <td className="max-w-[24rem] break-words px-2 py-1 text-xs">{r.ref ? r.ref.join(" ␟ ") : "—"}</td>
              <td className="max-w-[24rem] break-words px-2 py-1 text-xs">{r.ours ? r.ours.join(" ␟ ") : "—"}</td>
              <td className={`whitespace-nowrap px-2 py-1 text-xs ${TAG_CLS[r.status]}`}>{TAG_LABEL[r.status]}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const COVER_LABEL = labelMap("cmpCover");

function CoverBox({ id, side, c }: { id: string; side: "ref" | "ours"; c: CmpCoverSide }) {
  const t = useT();
  return (
    <div className="space-y-1">
      <h4 className="text-xs font-medium uppercase text-zinc-500 dark:text-zinc-400">{side === "ref" ? t("compare.reference") : "FlacFlow"}</h4>
      {c.present ? (
        <img src={api.compareCoverUrl(id, side)} alt={t("compare.coverSide", { side: side === "ref" ? t("compare.reference") : "FlacFlow" })} className="h-44 w-44 rounded-chip border border-zinc-200 object-contain dark:border-zinc-700" data-testid={`cmp-cover-${side}`} />
      ) : (
        <div className="flex h-44 w-44 items-center justify-center rounded-chip border border-dashed border-zinc-300 text-sm text-zinc-500 dark:text-zinc-400 dark:border-zinc-700">{t("compare.missing")}</div>
      )}
      {c.present && (
        <dl className="grid grid-cols-[auto_1fr] gap-x-2 text-xs">
          <dt className="text-zinc-500 dark:text-zinc-400">{t("common.format")}</dt>
          <dd>{c.mime}</dd>
          <dt className="text-zinc-500 dark:text-zinc-400">{t("compare.dimensions")}</dt>
          <dd>
            {c.width}×{c.height}
          </dd>
          <dt className="text-zinc-500 dark:text-zinc-400">{t("compare.size")}</dt>
          <dd>{((c.bytes ?? 0) / 1024).toFixed(1)} KiB</dd>
          <dt className="text-zinc-500 dark:text-zinc-400">{t("compare.type")}</dt>
          <dd>{c.type === 3 ? t("compare.front3") : c.type}</dd>
          <dt className="text-zinc-500 dark:text-zinc-400">sha256</dt>
          <dd className="font-mono">{c.sha256?.slice(0, 16)}…</dd>
        </dl>
      )}
    </div>
  );
}

function CoverTab({ id, cover }: { id: string; cover: CompareItem["cover"] }) {
  const t = useT();
  const bad = !["identical", "none"].includes(cover.status);
  return (
    <div className="space-y-3" data-testid="cmp-cover">
      <p className={`text-sm ${bad ? "font-medium text-amber-700 dark:text-amber-300" : ""}`} data-cover-status={cover.status}>
        {COVER_LABEL[cover.status]}
        {cover.dhash_distance !== undefined && ` · ${t("compare.hashDistance", { d: cover.dhash_distance, a: cover.ahash_distance ?? "" })}`}
      </p>
      <div className="flex flex-wrap gap-6">
        <CoverBox id={id} side="ref" c={cover.ref} />
        <CoverBox id={id} side="ours" c={cover.ours} />
      </div>
    </div>
  );
}

const SERIES = [
  { key: "ref", label: "compare.reference", color: "var(--plot-reference)", dash: "8 3" },
  { key: "ours", label: "compare.seriesFlacflow", color: "var(--plot-current)", dash: undefined },
  { key: "src", label: "compare.seriesSource", color: "var(--plot-source)", dash: "5 3" },
] as const;

/** Average spectra on a log frequency axis (plain SVG). */
export function SpectrumChart({ sp }: { sp: CmpSpectrum }) {
  const t = useT();
  const W = 760;
  const H = 300;
  const L = 48;
  const R = 12;
  const T = 12;
  const B = 32;
  const vals = SERIES.flatMap((s) => (sp[s.key] ?? []).filter((v): v is number => v !== null));
  if (vals.length === 0) return <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("compare.spectrumNotAvailable")}</p>;
  const hi = Math.ceil(Math.max(...vals) / 10) * 10;
  const lo = Math.max(hi - 120, Math.floor(Math.min(...vals) / 10) * 10);
  const fmin = sp.freqs[0] ?? 40;
  const fmax = sp.freqs[sp.freqs.length - 1] ?? 20000;
  const x = (f: number) => L + ((Math.log10(f) - Math.log10(fmin)) / (Math.log10(fmax) - Math.log10(fmin))) * (W - L - R);
  const y = (v: number) => T + ((hi - Math.max(lo, v)) / (hi - lo)) * (H - T - B);
  const xt = [100, 1000, 5000, 10000, 16000, 20000].filter((f) => f >= fmin && f <= fmax);
  const yt: number[] = [];
  for (let v = hi; v >= lo; v -= 20) yt.push(v);
  const path = (arr: (number | null)[]) => {
    let d = "";
    let pen = false;
    arr.forEach((v, i) => {
      if (v === null) {
        pen = false;
        return;
      }
      d += `${pen ? "L" : "M"}${x(sp.freqs[i] ?? fmin).toFixed(1)},${y(v).toFixed(1)}`;
      pen = true;
    });
    return d;
  };
  return (
    <figure data-testid="cmp-spectrum">
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full max-w-3xl" role="img" aria-label={t("compare.averageSpectrumReference")}>
        <rect x={L} y={T} width={W - L - R} height={H - T - B} className="fill-white stroke-zinc-300 dark:fill-zinc-950 dark:stroke-zinc-700" />
        {yt.map((v) => (
          <g key={v}>
            <line x1={L} x2={W - R} y1={y(v)} y2={y(v)} className="stroke-zinc-200 dark:stroke-zinc-800" />
            <text x={L - 6} y={y(v) + 3} textAnchor="end" className="fill-zinc-500 text-[10px]">
              {v}
            </text>
          </g>
        ))}
        {xt.map((f) => (
          <g key={f}>
            <line y1={T} y2={H - B} x1={x(f)} x2={x(f)} className="stroke-zinc-200 dark:stroke-zinc-800" />
            <text x={x(f)} y={H - B + 14} textAnchor="middle" className="fill-zinc-500 text-[10px]">
              {f >= 1000 ? `${f / 1000} k` : f}
            </text>
          </g>
        ))}
        <text x={W / 2} y={H - 4} textAnchor="middle" className="fill-zinc-500 text-[10px]">
          {t("compare.hzLogScale")}
        </text>
        {SERIES.map((s) => sp[s.key] && <path key={s.key} d={path(sp[s.key] as (number | null)[])} fill="none" stroke={s.color} strokeWidth={1.6} strokeDasharray={s.dash} data-series={s.key} />)}
      </svg>
      <figcaption className="mt-1 flex flex-wrap gap-4 text-xs">
        {SERIES.map((s) => (
          <span key={s.key} className="flex items-center gap-1.5">
            <svg width="22" height="8" aria-hidden>
              <line x1="0" x2="22" y1="4" y2="4" stroke={s.color} strokeWidth="2" strokeDasharray={s.dash} />
            </svg>
            {t(s.label)}
          </span>
        ))}
      </figcaption>
    </figure>
  );
}

function Row({ label, a, b, d, tone }: { label: string; a: string; b: string; d?: string; tone?: boolean }) {
  return (
    <tr className={`border-t border-zinc-100 dark:border-zinc-800 ${tone ? DIFF_CLS : ""}`}>
      <td className="px-2 py-1 text-zinc-600 dark:text-zinc-400">{label}</td>
      <td className="px-2 py-1 font-mono text-xs">{a}</td>
      <td className="px-2 py-1 font-mono text-xs">{b}</td>
      <td className="px-2 py-1 font-mono text-xs">{d ?? ""}</td>
    </tr>
  );
}

function AudioTab({ item }: { item: CompareItem }) {
  const t = useT();
  const a = item.audio;
  const m = a.metrics;
  const ld = a.loudness;
  const cut = a.cutoff;
  const th = item.verdict;
  const hz = (c: { cutoff_hz: number | null } | null | undefined) => (c?.cutoff_hz ? `${(c.cutoff_hz / 1000).toFixed(1)} kHz` : "—");
  return (
    <div className="space-y-4" data-testid="cmp-audio">
      {item.kind === "flac" && (
        <p className="text-sm">
          {t("compare.audioMd5")} <b className={a.md5_equal ? "text-green-700 dark:text-green-400" : "text-red-700 dark:text-red-400"}>{a.md5_equal ? t("compare.md5Equal") : t("compare.md5Different")}</b>
        </p>
      )}
      {m && (
        <>
          <table className="w-full max-w-3xl text-sm">
            <thead className="text-left text-xs uppercase text-zinc-500 dark:text-zinc-400">
              <tr>
                <th className="px-2 py-1">{t("compare.metric")}</th>
                <th className="px-2 py-1">{t("compare.reference")}</th>
                <th className="px-2 py-1">FlacFlow</th>
                <th className="px-2 py-1">{t("compare.flacflowRef")}</th>
              </tr>
            </thead>
            <tbody>
              <Row label={t("compare.fidelityToThe")} a={num(m.snr_ref_db, 1, " dB")} b={num(m.snr_ours_db, 1, " dB")} d={signed(a.delta_snr_db, 2, " dB")} tone={th.audio_causes.some((c) => c.code === "cmp.cause_snr_worse")} />
              <Row label={t("compare.integratedLoudness")} a={num(ld.ref.lufs, 1, " LUFS")} b={num(ld.ours.lufs, 1, " LUFS")} d={signed(a.delta_lufs, 2, " LU")} tone={th.audio_causes.some((c) => c.code === "cmp.cause_loudness")} />
              <Row label={t("compare.truePeak")} a={num(ld.ref.true_peak_db, 2, " dBTP")} b={num(ld.ours.true_peak_db, 2, " dBTP")} d={signed(a.delta_peak_db, 2, " dB")} />
              <Row label={t("compare.spectralCutoff")} a={hz(cut.ref)} b={hz(cut.ours)} d={t("compare.sourceValue", { value: hz(cut.src) })} />
            </tbody>
          </table>
          <dl className="grid max-w-3xl grid-cols-[auto_1fr] gap-x-4 gap-y-0.5 text-sm">
            <dt className="text-zinc-500 dark:text-zinc-400">{t("compare.sourceLoudnessPeak")}</dt>
            <dd className="font-mono text-xs">
              {num(ld.src.lufs, 1, " LUFS")} · {num(ld.src.true_peak_db, 2, " dBTP")}
            </dd>
            <dt className="text-zinc-500 dark:text-zinc-400">{t("compare.nullTestRef")}</dt>
            <dd className="font-mono text-xs" data-testid="cmp-null">
              {t("compare.nullResidual", { rms: num(m.null_residual_dbfs, 1, " dBFS"), rel: num(m.null_residual_rel_db, 1, " dB"), peak: m.null_max_abs })}
              {m.identical_pcm && t("compare.identicalPcm")}
            </dd>
            <dt className="text-zinc-500 dark:text-zinc-400">{t("compare.alignment")}</dt>
            <dd className="font-mono text-xs">
              {t("compare.alignmentInfo", { refLag: a.alignment.ref_lag, refConf: a.alignment.ref_confidence, oursLag: a.alignment.ours_lag, oursConf: a.alignment.ours_confidence, max: a.alignment.max_lag })}
            </dd>
            <dt className="text-zinc-500 dark:text-zinc-400">{t("compare.comparedRegion")}</dt>
            <dd className="font-mono text-xs">
              {t("compare.regionInfo", { seconds: m.region_seconds, rate: a.rate, channels: a.channels })}
            </dd>
          </dl>
          <SpectrumChart sp={a.spectrum} />
        </>
      )}
      {th.audio_causes.length > 0 && (
        <ul className={`list-disc pl-5 text-sm ${th.verdict === "audio_better" ? "text-green-700 dark:text-green-400" : "text-red-700 dark:text-red-300"}`}>
          {th.audio_causes.map((c, i) => (
            <li key={i}>{t.msg(c)}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function CompareDetail({ item }: { item: CompareItem }) {
  const t = useT();
  const [tab, setTab] = useState<Tab>("format");
  if (item.error)
    return (
      <p className="p-3 text-sm text-red-700 dark:text-red-300" data-testid="cmp-error">
        {t.msg(item.error)}
      </p>
    );
  return (
    <div className="space-y-3 p-3" data-testid="cmp-detail">
      <Tabs
        label={t("compare.comparisonDetail")}
        idPrefix={`cmp-${item.ref_id}`}
        value={tab}
        onChange={setTab}
        items={TABS.map((id) => ({ value: id, label: t(`compare.tab.${id}` as MessageKey) }))}
      />
      {TABS.map((id) => (
        <TabPanel key={id} idPrefix={`cmp-${item.ref_id}`} value={id} active={tab === id}>
          {id === "format" && <FormatTab rows={item.format.rows} />}
          {id === "tags" && <TagsTab tags={item.tags} />}
          {id === "cover" && <CoverTab id={item.ref_id} cover={item.cover} />}
          {id === "audio" && <AudioTab item={item} />}
        </TabPanel>
      ))}
    </div>
  );
}
