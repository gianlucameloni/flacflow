import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useDecodedPictures, useSourceImage } from "../components/useArtwork";
import { api } from "../api/client";
import { refreshAfterHistory } from "../api/historyQueue";
import type { AlbumSummary, IntegrationTrack, VersionIntegrationInput, VersionIntegrationPreview } from "../api/types";
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Dialog } from "../components/ui/Dialog";
import { toastUndoable } from "../hooks/useHistory";
import { useT } from "../i18n";
import { albumTitle, formatDuration } from "../lib";

const albumLabel = (album: AlbumSummary) => [albumTitle(album), album.provider_name, album.folder_rel].filter(Boolean).join(" · ");
const trackLabel = (track: IntegrationTrack) => `${track.disc}.${track.number ?? "?"} ${track.title} · ${formatDuration(track.duration)}`;
const layoutField = (field: string) => field.endsWith("_CREDIT_LAYOUT");

function Values({ values, field }: { values?: string[]; field: string }) {
  const t = useT();
  return <>{values?.length ? layoutField(field) ? t("versionIntegration.savedLayout") : values.join(" · ") : "—"}</>;
}

function FieldReview({ track, fields, onChange }: {
  track: VersionIntegrationPreview["tracks"][number];
  fields: string[];
  onChange: (fields: string[]) => void;
}) {
  const t = useT();
  return (
    <div className="space-y-2">
      {track.fields.length > 0 && <div className="overflow-auto">
        <table className="w-full text-left text-sm">
          <thead><tr className="border-b border-zinc-200 dark:border-zinc-700">
            <th className="p-2">{t("versionIntegration.field")}</th>
            <th className="p-2">{t("versionIntegration.audio")}</th>
            <th className="p-2">{t("versionIntegration.proposal")}</th>
            <th className="p-2">{t("versionIntegration.final")}</th>
          </tr></thead>
          {track.fields.map((field) => (
            <tbody key={field.key} className="border-b border-zinc-200 dark:border-zinc-700">
              <tr><th colSpan={4} className="p-2">
                <label className="flex items-center gap-2 font-normal">
                  <input type="checkbox" checked={fields.includes(field.key)} aria-label={t("versionIntegration.copyField", { key: field.key })}
                    onChange={(e) => onChange(e.target.checked ? [...fields, field.key] : fields.filter((key) => key !== field.key))} />
                  <b>{field.key}</b>
                  <Badge tone={field.category === "missing" ? "info" : "warn"}>{t(`versionIntegration.${field.category}`)}</Badge>
                </label>
              </th></tr>
              {Object.keys(field.after).map((tag) => (
                <tr key={tag}>
                  <th scope="row" className="p-2 pl-6 font-normal">{layoutField(tag) ? t("versionIntegration.artistLayout") : tag}</th>
                  <td className="break-all p-2"><Values values={field.before[tag]} field={tag} /></td>
                  <td className="break-all p-2"><Values values={field.after[tag]} field={tag} /></td>
                  <td className="break-all p-2">
                    <Values values={field.final[tag]} field={tag} />
                    <span className="block text-xs text-zinc-500 dark:text-zinc-400">{t(field.source === "donor" ? "versionIntegration.donor" : "versionIntegration.audio")}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          ))}
        </table>
      </div>}
      <details>
        <summary className="cursor-pointer text-sm">{t("versionIntegration.names")}</summary>
        <table className="mt-1 w-full text-left text-sm">
          <thead><tr>
            <th className="p-1">{t("versionIntegration.field")}</th>
            <th className="p-1">{t("versionIntegration.original")}</th>
            <th className="p-1">{t("versionIntegration.international")}</th>
            <th className="p-1">{t("versionIntegration.combined")}</th>
          </tr></thead>
          <tbody>{Object.entries(track.names).map(([field, names]) => (
            <tr key={field} className="border-t border-zinc-200 dark:border-zinc-700">
              <th scope="row" className="p-1 font-normal">{field}</th>
              {[names.original, names.international, names.combined].map((values, i) => <td className="break-all p-1" key={i}>{values.join(" · ") || "—"}</td>)}
            </tr>
          ))}</tbody>
        </table>
      </details>
    </div>
  );
}

export function VersionIntegration({ workspaceId, group, manualIds, audio, alternatives, onBack, onApply }: {
  workspaceId: number;
  group: string;
  manualIds?: number[];
  audio: AlbumSummary;
  alternatives: AlbumSummary[];
  onBack: () => void;
  onApply: () => void;
}) {
  const t = useT();
  const qc = useQueryClient();
  const [donor, setDonor] = useState(alternatives[0]!.id);
  const [mapping, setMapping] = useState<VersionIntegrationInput["mapping"]>({});
  const [fields, setFields] = useState<VersionIntegrationInput["fields"]>({});
  const [takeCover, setTakeCover] = useState(false);
  const input = {
    workspace_id: workspaceId, group, manual_ids: manualIds, audio_album_id: audio.id, donor_album_id: donor, mapping, fields, take_cover: takeCover,
  };
  const query = useQuery({
    queryKey: ["version-integration", input],
    queryFn: ({ signal }) => api.previewVersionIntegration(input, signal),
    placeholderData: (previous, previousQuery) => {
      const old = previousQuery?.queryKey[1] as VersionIntegrationInput | undefined;
      return old?.donor_album_id === donor ? previous : undefined;
    },
    staleTime: 0,
    gcTime: 0,
    retry: false,
  });
  const result = query.data;
  const file = useSourceImage(result?.cover?.file);
  const pictures = useDecodedPictures(result?.cover && !result.cover.file ? [result.cover.hash] : []);
  const coverUrl = result?.cover && (result.cover.file
    ? file?.hash === result.cover.hash ? file?.url : undefined
    : pictures(result.cover.hash)?.data);
  const apply = useMutation({
    mutationFn: (token: string) => api.applyVersionIntegration({ ...input, token }),
    onSuccess: (res) => {
      toastUndoable(qc, res, t("versionIntegration.applied"));
      refreshAfterHistory(qc, true);
      onApply();
    },
  });
  const unresolved = result?.tracks.filter((track) => track.match === "unresolved").length ?? 0;
  const taken = new Set(Object.values(mapping).filter((id) => id !== null));
  const selectMissing = () => setFields(Object.fromEntries((result?.tracks ?? []).map((track) => [
    track.id, [...new Set([...(fields[track.id] ?? []), ...track.fields.filter((field) => field.category === "missing").map((field) => field.key)])],
  ])));
  return (
    <Dialog open size="full" onClose={onBack} busy={apply.isPending} testId="version-integration"
      title={t("versionIntegration.open")} subtitle={t("versionIntegration.help")}
      footer={<>
        <Button disabled={apply.isPending} onClick={onBack}>{t("versionIntegration.back")}</Button>
        <Button variant="primary" data-testid="apply-version-integration"
          disabled={(takeCover && !coverUrl) || !result?.ready || query.isFetching || query.isPlaceholderData || apply.isPending}
          onClick={() => result && apply.mutate(result.token)}>{t("versionIntegration.apply")}</Button>
      </>}>
      <fieldset disabled={apply.isPending} className="space-y-4">
        <div className="grid gap-3 md:grid-cols-2">
          <div className="text-sm"><b className="block">{t("versionIntegration.audio")}</b>{albumLabel(audio)}</div>
          <label className="text-sm"><b className="block">{t("versionIntegration.donor")}</b>
            <select className="select mt-1 w-full" value={donor} onChange={(e) => {
              setDonor(Number(e.target.value));
              setMapping({});
              setFields({});
              setTakeCover(false);
              apply.reset();
            }}>
              {alternatives.map((album) => <option key={album.id} value={album.id}>{albumLabel(album)}</option>)}
            </select>
          </label>
        </div>
        {query.error && <Alert tone="error">{query.error.message}</Alert>}
        {apply.error && <Alert tone="error">{apply.error.message}</Alert>}
        {query.isPending && <div role="status">{t("versionIntegration.loading")}</div>}
        {result && <>
          <div className="flex flex-wrap items-center gap-3 text-sm">
            {result.cover ? <>
              <img src={coverUrl ?? undefined}
                alt={t("versionIntegration.donorCover")} className="h-14 w-14 rounded-chip object-contain" />
              <label className="flex items-center gap-2">
                <input type="checkbox" disabled={!coverUrl && !takeCover} checked={takeCover} onChange={(e) => setTakeCover(e.target.checked)} />
                {t("versionIntegration.takeCover")} · {result.cover.width} × {result.cover.height}
              </label>
              {takeCover && <Badge tone="info">{t("versionIntegration.coverPreview", { n: result.tracks.filter((track) => track.cover_changed).length })}</Badge>}
            </> : <span>{t("versionIntegration.noCover")}</span>}
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <Button size="sm" onClick={selectMissing} disabled={query.isPlaceholderData}>{t("versionIntegration.selectMissing")}</Button>
            <p className="text-sm text-zinc-600 dark:text-zinc-400">{t("versionIntegration.fieldHelp")}</p>
          </div>
          {unresolved > 0 && <Alert tone="warn">{t("versionIntegration.resolveTracks", { n: unresolved })}</Alert>}
          <div className="space-y-2">
            {result.tracks.map((track) => (
              <details key={track.id} className="card p-3" open={track.match === "unresolved" || undefined}>
                <summary className="cursor-pointer text-sm">
                  <b>{trackLabel(track)}</b>{" "}
                  <Badge tone={track.match === "unresolved" ? "warn" : "neutral"}>{t(`versionIntegration.${track.match}`)}</Badge>{" "}
                  {track.fields.length > 0 && <span className="text-xs">{t("versionIntegration.fieldCount", { n: (fields[track.id] ?? []).length, total: track.fields.length })}</span>}
                </summary>
                <div className="mt-2 space-y-3">
                  <label className="flex flex-wrap items-center gap-2 text-sm">{t("versionIntegration.trackDonor")}
                    <select className="select min-w-0 max-w-full" value={track.match === "auto" ? "" : track.donor_id ?? (track.match === "keep" ? "keep" : "")}
                      onChange={(e) => {
                        const next = { ...mapping };
                        const value = e.target.value;
                        if (value === "") delete next[track.id];
                        else next[track.id] = value === "keep" ? null : Number(value);
                        setMapping(next);
                        setFields({});
                      }}>
                      <option value="">{track.match === "auto" ? t("versionIntegration.autoNamed", { name: trackLabel(result.donors.find((item) => item.id === track.donor_id)!) }) : t("versionIntegration.automatic")}</option>
                      <option value="keep">{t("versionIntegration.keepTrack")}</option>
                      {result.donors.map((item) => <option key={item.id} value={item.id}
                        disabled={taken.has(item.id) && mapping[track.id] !== item.id}>{trackLabel(item)}</option>)}
                    </select>
                  </label>
                  <fieldset disabled={query.isPlaceholderData}>
                    <FieldReview track={track} fields={fields[track.id] ?? []}
                      onChange={(keys) => setFields({ ...fields, [track.id]: keys })} />
                  </fieldset>
                </div>
              </details>
            ))}
          </div>
          {result.unmatched_donor_ids.length > 0 && <details className="text-sm">
            <summary className="cursor-pointer">{t("versionIntegration.unusedTracks", { n: result.unmatched_donor_ids.length })}</summary>
            <ul className="ml-5 list-disc">
              {result.donors.filter((track) => result.unmatched_donor_ids.includes(track.id)).map((track) => <li key={track.id}>{trackLabel(track)}</li>)}
            </ul>
          </details>}
          <p className="text-sm text-zinc-600 dark:text-zinc-400">{t("versionIntegration.setAside", { n: result.excluded_album_ids.length })}</p>
        </>}
      </fieldset>
    </Dialog>
  );
}
