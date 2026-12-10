import type { AlbumSummary, Tier } from "../api/types";
import { tMsg, translate } from "../i18n";
import { WARNING_LABELS } from "../lib";

/**
 * What an album tells the user, in three tiers by consequence (docs/UX_REVIEW_2.md P1-3, P1-4):
 * block (stops the export), decision (needs the user: one-click fix), note (information, never counted).
 * The backend gives each of its findings a `tier` (core/tiers.py); what only the client knows (integrity,
 * analysis, destination check, provider) is mapped here with the same rule: by consequence, not by source.
 * One fact lives in one place and positive states ("intact", "CD consistent", "embedded") are never items.
 */

export type StatusFix =
  | { kind: "uniform"; tag: string; values: string[] }
  | { kind: "disc_total"; total: number }
  | { kind: "crop"; hash: string; track_ids: number[] }
  | { kind: "cover_search" }
  | { kind: "focus"; tag: string };

export interface StatusItem {
  key: string;
  tier: Tier;
  text: string;
  fix?: StatusFix;
}

export interface AlbumStatusModel {
  block: StatusItem[];
  decision: StatusItem[];
  notes: StatusItem[];
  /** what the pill shows */
  level: "block" | "decision" | "pending" | "ready";
  pill: string;
}

const t = translate;

export function suspectDetail(a: AlbumSummary): string | null {
  const bf = a.analysis.by_finding;
  const parts: string[] = [];
  if ((bf.upsampled ?? 0) > 0) parts.push(t("status.suspectUpsampled"));
  if ((bf.lossy_source ?? 0) > 0) parts.push(t("status.suspectLossy"));
  if ((bf.fake_24bit ?? 0) > 0) parts.push(t("status.suspectFake24"));
  return parts.length ? parts.join(", ") : null;
}

export function albumStatus(a: AlbumSummary): AlbumStatusModel {
  const block: StatusItem[] = [];
  const decision: StatusItem[] = [];
  const notes: StatusItem[] = [];
  const push = (it: StatusItem) => (it.tier === "block" ? block : it.tier === "decision" ? decision : notes).push(it);

  // the same missing tag reported by the album summary and by check_required: one item (the pipeline's)
  const missing = new Set(
    a.check_warnings
      .filter((c) => typeof c.message === "object" && c.message?.code === "rule.tag_missing")
      .map((c) => String((c.message as { params?: { tag?: string } }).params?.tag ?? "").toUpperCase()),
  );

  const i = a.integrity;
  if (i.corrupt > 0) push({ key: "corrupt", tier: "block", text: t("status.corruptTracks", { n: i.corrupt }) });
  if (i.error > 0) push({ key: "int-error", tier: "decision", text: t("workspace.checkFailedOn", { n: i.error }) });
  if (i.unverifiable > 0) push({ key: "int-md5", tier: "note", text: t("workspace.unverifiableMd5Missing", { n: i.unverifiable }) });

  for (const w of a.warning_items) {
    const tag = w.code === "tag_missing" ? (w.tag ?? "") : "";
    if (tag && missing.has(tag.toUpperCase())) continue;
    if (w.code === "disc_total" && w.message) {
      push({
        key: "disc-total",
        tier: w.tier,
        text: tMsg(w.message),
        fix: w.data?.disc_total_fix ? { kind: "disc_total", ...w.data.disc_total_fix } : undefined,
      });
      continue;
    }
    push({
      key: `w:${w.code}${tag ? `:${tag}` : ""}`,
      tier: w.tier,
      text: tag ? t("warning.tag_missing", { tag }) : (WARNING_LABELS[w.code] ?? w.code),
      fix: tag ? { kind: "focus", tag } : undefined,
    });
  }
  for (const [n, c] of a.check_warnings.entries()) {
    const code = typeof c.message === "object" ? c.message?.code : "";
    const tag = code === "rule.tag_missing" ? String((c.message as { params?: { tag?: string } }).params?.tag ?? "") : "";
    let fix: StatusFix | undefined;
    if (c.data?.fix) fix = { kind: "uniform", ...c.data.fix };
    else if (c.data?.crop) fix = { kind: "crop", ...c.data.crop };
    else if (c.data?.cover_search) fix = { kind: "cover_search" };
    else if (tag) fix = { kind: "focus", tag };
    push({ key: `c:${n}`, tier: c.tier, text: `${tMsg(c.message)}${c.count > 1 ? ` (×${c.count})` : ""}`, fix });
  }

  const suspect = suspectDetail(a);
  if (suspect) push({ key: "suspect", tier: "note", text: t("status.suspect", { detail: suspect }) });
  const dc = a.dest_check;
  if (dc && dc.present.length > 0)
    push({ key: "present", tier: "note", text: t("status.alreadyExported", { list: [...new Set(dc.present.map((p) => tMsg(p.label)))].join(", ") }) });
  if (dc && dc.duplicates.length > 0) push({ key: "dup", tier: "note", text: t("workspace.likelyDuplicate") });
  if (a.provider_id === null && a.suggested_provider_id === null) push({ key: "no-provider", tier: "note", text: t("status.noProvider") });

  // before the pipeline has run, what it would fix is not a finding yet (UX review 2, P2-10): only a corrupt file
  // is a real block; the rest is counted after the pipeline
  if (a.pipeline_pending) {
    block.splice(0, block.length, ...block.filter((b) => b.key === "corrupt"));
    // the disc total reads the tags, not the pipeline: it stays
    decision.splice(0, decision.length, ...decision.filter((d) => d.key === "disc-total"));
  }
  let level: AlbumStatusModel["level"] = "ready";
  let pill = t("status.ready");
  if (block.length > 0) {
    level = "block";
    pill = t("status.blocked", { reason: block[0]!.text.replace(/\s*\(×\d+\)$/, "") });
  } else if (a.pipeline_pending) {
    level = "pending";
    pill = t("status.pipelinePending");
  } else if (decision.length > 0) {
    level = "decision";
    pill = t("status.decide", { n: decision.length });
  }
  return { block, decision, notes, level, pill };
}

/** An album that can go to the export (no blocking finding). */
export const isBlocked = (a: AlbumSummary) => albumStatus(a).level === "block";
