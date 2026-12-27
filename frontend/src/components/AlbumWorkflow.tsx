import { Link, useNavigate } from "@tanstack/react-router";
import { ArrowRight, GitCompare, Play, Sparkles, Table2 } from "lucide-react";
import { createPortal } from "react-dom";
import type { AlbumSummary } from "../api/types";
import { useT } from "../i18n";
import { albumTitle } from "../lib";
import { GuideSplit } from "./GuideSplit";
import { MenuHeading, MenuItem, MenuSep } from "./Popover";
import { albumStatus } from "./statusModel";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";

function needsGuide(a: AlbumSummary) {
  return !!a.normalization_status || a.pipeline_pending || albumStatus(a).decision.length > 0 ||
    a.findings.some(f => !f.dismissed && f.key.startsWith("tag_missing:"));
}

/** Keep the displayed order within each priority and never widen a filtered selection. */
export function albumFlow(scope: AlbumSummary[], workspaceId: number | undefined, scoped: boolean) {
  const eligible = scope.filter(a => !a.version_status);
  const todo = eligible.filter(needsGuide);
  const queue = [...todo.filter(a => a.normalization_status), ...todo.filter(a => !a.normalization_status)];
  const ready = eligible.filter(a => albumStatus(a).level === "ready");
  const readyIds = new Set(ready.map(a => a.id));
  const exclude = eligible.filter(a => !readyIds.has(a.id)).map(a => a.id).join(",");
  const search = {
    ...(scoped && workspaceId != null ? { selection: `${workspaceId}:${scope.map(a => a.id).join(",")}` } : {}),
    ...(exclude ? { exclude } : {}),
  };
  return { eligible, queue, ready, search };
}

type Flow = ReturnType<typeof albumFlow>;

/** Walk the original selection once, wrapping around when work started in the middle. */
export function nextNormalizationAlbum(albums: AlbumSummary[], current: number, order?: number[]) {
  const eligible = new Map(albums.filter(a => !a.version_status).map(a => [a.id, a]));
  if (!eligible.has(current)) return;
  const ids = order?.includes(current) ? order : [...eligible.keys()];
  const start = ids.indexOf(current);
  for (let offset = 1; offset < ids.length; offset++) {
    const id = ids[(start + offset) % ids.length]!;
    const album = eligible.get(id);
    if (album && id !== current && (album.normalization_status || !album.normalization_applied)) return id;
  }
}

export function nextInWorkspace(albums: AlbumSummary[], current: number, workspaceId?: number) {
  let order: number[] | undefined;
  try {
    const saved = JSON.parse(sessionStorage.getItem("ff-normalize-order") ?? "null");
    if (saved?.workspaceId === workspaceId && Array.isArray(saved?.ids)) order = saved.ids;
  } catch { /* use workspace order when private storage is unavailable */ }
  return nextNormalizationAlbum(albums, current, order);
}

function remember(workspaceId: number | undefined, albums: AlbumSummary[]) {
  try {
    sessionStorage.setItem("ff-normalize-order", JSON.stringify({ workspaceId, ids: albums.map(a => a.id) }));
  } catch { /* use workspace order when private storage is unavailable */ }
}

function guideLabel(a: AlbumSummary, t: ReturnType<typeof useT>) {
  const draft = a.normalization_status;
  if (!draft) return t(needsGuide(a) ? "workspace.normalize" : "workspace.revisit");
  if (draft.stale) return t("workspace.compareDraft");
  return draft.step < 0 ? t("workspace.resume") : t("workspace.resumeStep", { n: draft.step + 1 });
}

function GuideAlbumBadge({ album }: { album: AlbumSummary }) {
  const title = albumTitle(album);
  const { artist, year } = album;
  return (
    <span data-testid="guide-album-badge" title={[title, artist, year].filter(Boolean).join(" · ")}
      className="min-w-0 border-s border-current/30 ps-3 pe-1 text-left max-sm:border-s-0 max-sm:ps-0 max-sm:text-center max-sm:order-last max-sm:w-full sm:max-w-64">
      <span className="block truncate text-sm font-semibold leading-4">{title}</span>
      {(artist || year) && (
        <span className="flex items-baseline max-sm:justify-center gap-1 text-xs leading-4 font-medium">
          {artist && <span className="truncate">{artist}</span>}
          {year && <span className="shrink-0 tabular-nums">{artist && "· "}{year}</span>}
        </span>
      )}
    </span>
  );
}

export function AlbumRowActions({ album, remember }: { album: AlbumSummary; remember: () => void }) {
  const t = useT();
  const params = { albumId: String(album.id) };
  const manual = t("workspace.manualNamed", { name: albumTitle(album) });
  const action = guideLabel(album, t);
  return (
    <>
      <td className="px-2 py-2 text-center">
        <Link to="/album/$albumId" params={params} search={{ review: "normalize" }} data-testid="workspace-guide-row"
          aria-label={`${action} · ${albumTitle(album)}`} onClick={remember}
          className={`btn btn-sm ${needsGuide(album) ? "btn-accent" : "btn-ghost"}`}>
          <Sparkles size={13} aria-hidden />{action}
        </Link>
      </td>
      <td className="px-2 py-2 text-center">
        <Link to="/album/$albumId" params={params} data-testid="workspace-manual-row" className="btn btn-sm btn-ghost btn-icon"
          title={manual} aria-label={manual} onClick={remember}>
          <Table2 size={15} aria-hidden />
        </Link>
      </td>
    </>
  );
}

export function AlbumWorkflow({ slot, flow, workspaceId, selected, filtered, compareFirst, runRules, rulesDisabled }: {
  slot: HTMLElement | null; flow: Flow; workspaceId: number | undefined;
  selected: number; filtered: boolean; compareFirst: boolean; runRules: () => void; rulesDisabled: boolean;
}) {
  const t = useT();
  const navigate = useNavigate();
  if (!slot) return null;
  const { queue, ready, eligible, search } = flow;
  const next = queue[0];
  if (selected && !next) return null; // selection actions already offer both rules and export
  const pending = eligible.filter(a => a.pipeline_pending).length;
  const RuleIcon = compareFirst ? GitCompare : Play;
  const rules = compareFirst ? t("versions.compare") : t("workspace.onlyRules", { n: eligible.length });
  const exportLabel = ready.length ? t("workspace.readyExport", { n: ready.length }) : t("workspace.goToExport");
  const rulesHint = compareFirst ? rules : filtered && !selected ? rules : t("workspace.runRulesOnAlbumsN", { n: selected });
  const normalize = (a: AlbumSummary) => {
    remember(workspaceId, [a, ...queue.filter(item => item.id !== a.id)]);
    void navigate({ to: "/album/$albumId", params: { albumId: String(a.id) }, search: { review: "normalize" } });
  };
  return createPortal(
    <div className="flex max-w-full flex-wrap items-center gap-2" data-testid="flow-buttons">
      {next ? (
        <GuideSplit primary testId="workspace-guide-menu" label={t("workspace.guideActions")}
          action={
            <Link to="/album/$albumId" params={{ albumId: String(next.id) }} search={{ review: "normalize" }}
              onClick={() => remember(workspaceId, queue)} className="btn btn-primary min-w-0 gap-2 py-1 max-sm:flex-wrap" data-testid="workspace-guide-next">
              <span className="inline-flex items-center gap-1.5">
                <Sparkles size={15} aria-hidden className="shrink-0" />{guideLabel(next, t)}
              </span>
              <GuideAlbumBadge album={next} />
              <Badge tone="warn" className="max-sm:whitespace-normal">{t(selected ? "workspace.reviewSelected" : "workspace.reviewCount", { n: queue.length })}</Badge>
            </Link>
          }>
          {close => <>
            <MenuHeading>{selected ? t("workspace.onAlbumsSelectedN", { n: selected }) :
              filtered ? t("workspace.visibleAlbums") : t("common.workspace")}</MenuHeading>
            <MenuItem data-testid="run-pipeline" disabled={rulesDisabled} onClick={() => { close(); runRules(); }}>
              <RuleIcon size={14} aria-hidden />
              <span>{rules}
                {!compareFirst && <span className="block text-xs text-zinc-500 dark:text-zinc-400">{t("workspace.reviewRules")}</span>}
                {!compareFirst && pending > 0 && <Badge tone="warn" data-testid="pipeline-pending">{t("workspace.pendingBadgeAlbums", { n: pending })}</Badge>}
              </span>
            </MenuItem>
            <MenuSep />
            <MenuHeading>{t("workspace.singleGuide")}</MenuHeading>
            {eligible.map(a => (
              <MenuItem key={a.id} onClick={() => { close(); normalize(a); }}>
                <Sparkles size={14} aria-hidden className="shrink-0" />
                <span className="[overflow-wrap:anywhere]">{albumTitle(a)}
                  <span className="block text-xs text-zinc-500 dark:text-zinc-400">
                    {a.normalization_status ? guideLabel(a, t) : albumStatus(a).pill}
                  </span>
                </span>
              </MenuItem>
            ))}
          </>}
        </GuideSplit>
      ) : (
        <Button icon={RuleIcon} onClick={runRules} data-testid="run-pipeline" title={rulesHint} disabled={rulesDisabled}>
          {rules}
        </Button>
      )}
      {!selected && <Link to="/export" search={search} data-testid="go-export" title={t(ready.some(a => a.normalization_status) ? "guide.savedOnly" : "workspace.nextStepWrite")}
        className={`btn ${!next && ready.length ? "btn-primary" : ""}`}>
        {exportLabel} <ArrowRight size={15} aria-hidden />
      </Link>}
    </div>, slot,
  );
}

export { remember as rememberAlbumOrder };
