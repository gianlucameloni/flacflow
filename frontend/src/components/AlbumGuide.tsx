import { Link, useNavigate } from "@tanstack/react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { albumTitle } from "../lib";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Check, ListChecks, Play, Sparkles, Trash2 } from "lucide-react";
import type { AlbumSummary } from "../api/types";
import { useT } from "../i18n";
import { AlbumStatus } from "./AlbumStatus";
import { GuideSplit } from "./GuideSplit";
import { MenuHeading, MenuItem, MenuSep } from "./Popover";
import { ProviderPicker, ruleProviderOf } from "./ProviderPicker";
import { guideStages } from "./normalize/stages";
import { preparationFields, albumStatus } from "./statusModel";
import { Badge } from "./ui/Badge";

export function guideState(album: AlbumSummary) {
  const model = albumStatus(album);
  const draft = album.normalization_status;
  const { included, filled, missing } = preparationFields(album);
  const ready = !album.version_status && !draft && !missing.length && !album.rule_conflicts && model.level === "ready";
  return { model, draft, included, filled, missing, ready };
}

interface Props {
  album: AlbumSummary;
  state: ReturnType<typeof guideState>;
  selectionActive: boolean;
  hiddenTracks: number;
  onFocusTag: (key: string) => void;
  onRules: () => void;
}

export function AlbumGuide({ album, state, selectionActive, hiddenTracks, onFocusTag, onRules }: Props) {
  const t = useT();
  const navigate = useNavigate();
  const [deleting, setDeleting] = useState(false);
  const { model, draft, included, filled, missing, ready } = state;
  const providerId = ruleProviderOf(album);
  const provider = album.provider_name ?? album.suggested_provider_name;
  const profile = [
    album.rules_use_common && t("be.label.pipeline_common"),
    provider && !album.provider_name ? t("rules.suggestedName", { name: provider }) : provider,
  ].filter(Boolean).join(" + ");
  const scope = [t("detail.whole"), t("count.track", { n: album.track_count }), hiddenTracks > 0 && t("advanced.hidden", { n: hiddenTracks })].filter(Boolean).join(" · ");
  const label = draft ? t(draft.stale ? "guide.compare" : draft.step < 0 ? "guide.resumeStart" : "guide.resume", { n: draft.step + 1 })
    : t(ready ? "detail.reopen" : "norm.title");
  const params = { albumId: String(album.id) };
  const hasFindings = model.block.length + model.decision.length + model.suggestions.length > 0;
  const reached = new Set(draft ? [...(draft.visited ?? []), ...(draft.step >= 0 ? [draft.step] : [])] : []);

  return (
    <section data-testid="flow-buttons" className={`space-y-2 rounded-(--radius-panel) border px-3 sm:px-4 ${ready
      ? "border-emerald-300 bg-emerald-50/50 py-2 dark:border-emerald-800 dark:bg-emerald-950/30"
      : "border-indigo-200 bg-indigo-50/50 py-3 dark:border-indigo-400/30 dark:bg-indigo-950/25"}`}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3" data-testid="guided-summary">
        {ready ? (
          <div className="flex min-w-0 flex-1 basis-72 flex-wrap items-center gap-2 text-sm" data-testid="review-ok" data-status="ready">
            <Badge tone="ok"><Check size={14} aria-hidden />{t("detail.tagsComplete")}</Badge>
            <span className="text-zinc-600 dark:text-zinc-300">{[t("detail.complete"), profile].filter(Boolean).join(" · ")}</span>
          </div>
        ) : (
          <div className="min-w-0 flex-1 basis-96 space-y-1 text-sm [overflow-wrap:anywhere]">
            <h2 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-indigo-800 dark:text-indigo-300">
              <Sparkles size={14} aria-hidden />{t("guide.heading")} · {scope}
            </h2>
            <div className="flex flex-wrap items-center gap-2">
              <strong>{t(draft ? "norm.saved" : "detail.finish")}</strong>
              {album.pipeline_pending && <span className="min-w-0 wrap-anywhere text-xs text-zinc-600 dark:text-zinc-300"><ListChecks className="mr-1 inline" size={14} aria-hidden />{[t(included ? "guide.preparation" : "norm.rulesOut"), profile].filter(Boolean).join(" · ")}</span>}
            </div>
            {!!filled.length && <p>{t("guide.filled", { tags: filled.join(", ") })}</p>}
            {!!missing.length && <p>{t("guide.missing", { tags: missing.join(", ") })}</p>}
            {!!album.rule_conflicts && <Badge tone="warn" className="max-w-full whitespace-normal wrap-anywhere">{t("guide.overlap", { tags: album.rule_conflict_fields?.join(", ") ?? "" })}</Badge>}
            <p className="text-xs text-zinc-600 dark:text-zinc-400">{t("detail.confirm")}</p>
          </div>
        )}
        <GuideSplit primary={!ready} testId="album-guide-options" label={t("detail.options")} action={
          <Link title={t("guide.scope")} className={`btn ${ready ? "btn-ghost btn-sm" : "btn-primary"}`} data-testid="normalize-album" to="/album/$albumId"
            params={params} search={{ review: "normalize" }}>
            <Sparkles size={14} aria-hidden />{label}
          </Link>
        }>
          {close => <>
            <MenuHeading>{scope}</MenuHeading>
            <MenuItem data-testid="album-rules-only" disabled={album.version_status === "excluded"} onClick={() => { close(); onRules(); }}>
              <Play size={15} aria-hidden />
              <span>{t("detail.rulesOnly")}<small className="block text-zinc-600 dark:text-zinc-400">
                {[profile, t(draft ? "guide.savedOnly" : "advanced.preview")].filter(Boolean).join(" · ")}
              </small></span>
            </MenuItem>
            <MenuSep />
            {draft && (
              <>
                <MenuHeading>{t("advanced.direct")} · {t("advanced.draft")}</MenuHeading>
                {guideStages.map(([field, key], index) => {
                  const unlocked = reached.has(index);
                  return (
                    <MenuItem
                      key={field}
                      disabled={!unlocked}
                      data-testid={`guide-step-${field}`}
                      onClick={() => {
                        close();
                        void navigate({ to: "/album/$albumId", params, search: { review: "normalize", field } });
                      }}
                    >
                      {index + 1} · {t(key)}
                    </MenuItem>
                  );
                })}
                <MenuItem data-testid="guide-delete-draft" onClick={() => { close(); setDeleting(true); }}>
                  <Trash2 size={15} aria-hidden />{t("guide.deleteDraft")}
                </MenuItem>
                <MenuSep />
              </>
            )}
            <div className="space-y-1 px-3 py-1 text-xs" onKeyDown={event => event.stopPropagation()}>
              <p>{t("advanced.changeProfile")}</p>
              <ProviderPicker album={album} hideEdit />
            </div>
            <MenuItem data-testid="provider-rules-link" onClick={() => {
              close();
              void navigate({ to: "/settings", search: { tab: "albums", section: "rules", provider: providerId == null ? undefined : String(providerId) } });
            }}>{t("advanced.configure")}</MenuItem>
          </>}
        </GuideSplit>
      </div>
      {deleting && <DeleteDraft key={album.id} album={album} close={() => setDeleting(false)} />}
      {hasFindings && <AlbumStatus album={album} density="strip" onFocusTag={onFocusTag} selectionActive={selectionActive} />}
    </section>
  );
}

function DeleteDraft({ album, close }: { album: AlbumSummary; close: () => void }) {
  const t = useT();
  const client = useQueryClient();
  const id = album.id;
  // Bind confirmation to the draft version seen when the dialog opened.
  const snapshot = useQuery({
    queryKey: ["delete-normalization", id],
    queryFn: () => api.normalization(id),
    staleTime: Infinity, gcTime: 0, retry: false,
  });
  const remove = useMutation({
    mutationFn: () => api.saveNormalization(id, snapshot.data!.version, snapshot.data!.review_revision, null),
    onSuccess: close,
    onSettled: () => {
      for (const queryKey of [["albums"], ["album-tracks", id], ["normalize-context", id]]) {
        void client.invalidateQueries({ queryKey });
      }
    },
  });
  const error = snapshot.error ?? remove.error;
  return (
    <Dialog open destructive size="sm" title={t("guide.deleteDraft")} subtitle={albumTitle(album)}
      testId="delete-draft-dialog" onClose={close} busy={remove.isPending}
      footer={<>
        <Button onClick={close} disabled={remove.isPending}>{t("common.cancel")}</Button>
        <Button variant="danger" disabled={!snapshot.data?.draft || remove.isPending || !!error}
          onClick={() => remove.mutate()}>{t("guide.deleteDraft")}</Button>
      </>}>
      <p>{t("guide.deleteDraftHelp")}</p>
      {snapshot.isPending && <p role="status">{t("common.loading")}</p>}
      {error && <p role="alert">{error.message}</p>}
      {snapshot.data && !snapshot.data.draft && <p role="alert">{t("metadata.stale")}</p>}
    </Dialog>
  );
}
