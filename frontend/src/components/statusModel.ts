import type { AlbumSummary, FindingAction, Tier } from "../api/types";
import { tMsg, translate } from "../i18n";

/**
 * Album findings are grouped by consequence.
 * block (stops the export), decision (needs the user: one-click fix), note (information, never counted).
 * The backend gives each of its findings a `tier` (core/tiers.py); what only the client knows (integrity,
 * analysis, destination check, provider) is mapped here with the same rule: by consequence, not by source.
 * One fact lives in one place and positive states ("intact", "CD consistent", "embedded") are never items.
 */

export interface StatusItem {
  key: string;
  tier: Tier;
  text: string;
  /** one way to deal with it (backend core/findings.py shape) */
  action?: FindingAction;
  /** «Keep as is»: decisions and notes, never a block or a client-only item */
  dismissible: boolean;
  dismissed: boolean;
}

export interface AlbumStatusModel {
  block: StatusItem[];
  decision: StatusItem[];
  notes: StatusItem[];
  /** notes with a `review` action (international titles, a better cover): shown as «Suggestions», never counted */
  suggestions: StatusItem[];
  /** findings kept as is: listed in the details, counted nowhere */
  kept: StatusItem[];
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

/** What only the client knows (integrity, destination, provider): the same item shape, never dismissible. */
const local = (key: string, tier: Tier, text: string): StatusItem => ({ key, tier, text, dismissible: false, dismissed: false });

export function albumStatus(a: AlbumSummary): AlbumStatusModel {
  const block: StatusItem[] = [];
  const decision: StatusItem[] = [];
  const notes: StatusItem[] = [];
  const suggestions: StatusItem[] = [];
  const kept: StatusItem[] = [];
  const push = (it: StatusItem) =>
    (it.dismissed ? kept : it.tier === "block" ? block : it.tier === "decision" ? decision : it.action?.type === "review" ? suggestions : notes).push(it);

  const i = a.integrity;
  if (i.corrupt > 0) push(local("corrupt", "block", t("status.corruptTracks", { n: i.corrupt })));
  if (i.error > 0) push(local("int-error", "decision", t("workspace.checkFailedOn", { n: i.error })));
  if (i.unverifiable > 0) push(local("int-md5", "note", t("workspace.unverifiableMd5Missing", { n: i.unverifiable })));

  for (const f of a.findings) {
    push({
      key: f.key,
      tier: f.tier,
      text: `${tMsg(f.message)}${f.count > 1 ? ` (×${f.count})` : ""}`,
      action: f.action,
      dismissible: f.dismissible,
      dismissed: f.dismissed,
    });
  }

  const suspect = suspectDetail(a);
  if (suspect) push(local("suspect", "note", t("status.suspect", { detail: suspect })));
  const dc = a.dest_check;
  if (dc && dc.present.length > 0)
    push(local("present", "note", t("status.alreadyExported", { list: [...new Set(dc.present.map((p) => tMsg(p.label)))].join(", ") })));
  if (dc && dc.duplicates.length > 0) push(local("dup", "note", t("workspace.likelyDuplicate")));
  if (a.provider_id === null && a.suggested_provider_id === null) push(local("no-provider", "note", t("status.noProvider")));

  // While the pipeline is pending, show corrupt files as blocks and defer findings the rules may fix.
  if (a.pipeline_pending) {
    block.splice(0, block.length, ...block.filter((b) => b.key === "corrupt"));
    // the disc total reads the tags, not the pipeline: it stays
    decision.splice(0, decision.length, ...decision.filter((d) => d.key === "disc_total"));
  }
  let level: AlbumStatusModel["level"] = "ready";
  let pill = t("status.ready");
  if (block.length > 0) {
    level = "block";
    pill = t("status.blocked", { reason: block[0]!.text.replace(/\s*\(×\d+\)$/, "") });
  } else if (a.pipeline_pending) {
    level = "pending";
    pill = t("status.rulesPending");
  } else if (decision.length > 0) {
    level = "decision";
    pill = t("status.decide", { n: decision.length });
  }
  return { block, decision, notes, suggestions, kept, level, pill };
}

/** An album that can go to the export (no blocking finding). */
export const isBlocked = (a: AlbumSummary) => albumStatus(a).level === "block";

/** Pending findings are normally deferred. Show gaps the chosen preparation cannot fill. */
export function preparationFields(album: AlbumSummary) {
  const draft = album.normalization_status;
  const included = album.pipeline_pending && (!draft || draft.include_rules);
  const filled = included ? album.rules_fill ?? [] : [];
  const missing = [...new Set(album.findings.filter(f => !f.dismissed && f.key.startsWith("tag_missing:"))
    .map(f => f.key.slice("tag_missing:".length)).filter(tag => !filled.includes(tag)))];
  return { included, filled, missing };
}
