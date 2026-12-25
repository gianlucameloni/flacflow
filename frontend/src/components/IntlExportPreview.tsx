import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { IntlExportPreviewRequest, IntlExportProjection } from "../api/types";
import { tMsg, useT } from "../i18n";

export function IntlExportedTags({ albumId, body, trackLabel, id, draft }: {
  albumId: number;
  id?: string;
  body: IntlExportPreviewRequest;
  trackLabel: (id: number) => string;
  draft?: boolean;
}) {
  const t = useT();
  const panel = useRef<HTMLDivElement>(null);
  const revealed = useRef(false);
  const filter = new Set(body.track_ids);
  const edits = body.edits.flatMap((edit) => {
    const track_ids = edit.track_ids.filter((id) => filter.has(id));
    return track_ids.length ? [{ ...edit, track_ids }] : [];
  });
  const request = JSON.stringify({ ...body, edits });
  const [submitted, setSubmitted] = useState(request);
  useEffect(() => {
    const timer = setTimeout(() => setSubmitted(request), 200);
    return () => clearTimeout(timer);
  }, [request]);
  const q = useQuery({
    queryKey: ["intl-export-preview", albumId, submitted],
    queryFn: ({ signal }) => api.intlExportPreview(albumId, JSON.parse(submitted) as IntlExportPreviewRequest, signal),
    enabled: request === submitted,
    gcTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
    placeholderData: (previous) => previous,
  });
  const updating = request !== submitted || q.isPending || q.isPlaceholderData;
  useEffect(() => {
    const element = panel.current;
    if (updating || revealed.current || !element) return;
    revealed.current = true;
    const scroller = element.closest<HTMLElement>("[data-dialog-body]");
    if (!scroller) return;
    const { top, bottom } = scroller.getBoundingClientRect();
    const bounds = element.getBoundingClientRect();
    // Reveal the expanded projection without scrolling away its heading.
    const offset = Math.min(bounds.bottom - bottom + 8, bounds.top - top - 8);
    if (offset > 0) scroller.scrollTop += offset;
  }, [updating]);

  const enabled = q.data?.destinations.filter((destination) => destination.enabled) ?? [];
  const disabled = q.data?.destinations.filter((destination) => !destination.enabled) ?? [];
  return (
    <div
      id={id}
      ref={panel}
      className={`@container space-y-1 text-xs text-zinc-600 [overflow-wrap:anywhere] dark:text-zinc-400 ${draft === undefined ? "rounded-chip border border-zinc-200 p-2 dark:border-zinc-700" : ""}`}
      aria-busy={updating}
    >
      {draft !== undefined && <p className="text-sm">{t(draft ? "intlReview.previewSelected" : "intlReview.previewSaved")}</p>}
      {updating && <p role="status">{t("intlReview.exportLoading")}</p>}
      {q.isError && !updating && <p role="status">{t("intlReview.exportUnavailable")}</p>}
      {q.data?.destinations.length === 0 && <p>{t("intlReview.exportNoDestinations")}</p>}
      <div className={updating ? "opacity-50" : undefined}>
        {enabled.length > 0 && <DestinationTags destinations={enabled} tag={body.tag} trackLabel={trackLabel} />}
        {disabled.length > 0 && (
          <details>
            <summary className="cursor-pointer text-indigo-700 dark:text-indigo-300">{t("intlReview.exportOffByDefault")}</summary>
            <DestinationTags destinations={disabled} tag={body.tag} trackLabel={trackLabel} />
          </details>
        )}
      </div>
    </div>
  );
}

function DestinationTags({ destinations, tag, trackLabel }: {
  destinations: IntlExportProjection["destinations"];
  tag: IntlExportPreviewRequest["tag"];
  trackLabel: (id: number) => string;
}) {
  const t = useT();
  const keys = [tag, `${tag}_ORIGINAL`, `${tag}_INTL`];
  const plural = `${tag}S`;
  if ((tag === "ARTIST" || tag === "ALBUMARTIST") &&
      destinations.some((dest) => dest.outputs.some((out) => out.tags[plural]?.length))) {
    keys.push(plural);
  }
  return (
    <table className="w-full table-fixed text-left">
      <tbody className="divide-y divide-zinc-200 dark:divide-zinc-700">
        {destinations.map(({ profile_id, profile, format, label, outputs }) => (
          <tr key={`${profile_id}-${format}`} data-testid="intl-export-destination" data-format={format}>
            <th scope="row" className="w-1/4 py-1.5 pr-2 align-top text-sm font-semibold text-zinc-900 dark:text-zinc-100 @lg:w-28">
              {tMsg(label)}<span className="block text-xs font-normal text-zinc-600 dark:text-zinc-400">{profile}</span>
            </th>
            <td className="space-y-1 py-1.5 align-top">
              {outputs.length === 0 && <p>{t("intlReview.exportIncompatible")}</p>}
              {outputs.map(({ track_ids, tags, error, loss_codes }) => (
                <div key={track_ids.join(",")}>
                  {outputs.length > 1 && <p>{track_ids.map(trackLabel).join(" · ")}</p>}
                  {loss_codes?.map((code) => <p key={code} className="text-amber-700 dark:text-amber-300">{t(`metadata.loss.${code}`)}</p>)}
                  {error ? (
                    <p className="text-amber-700 dark:text-amber-300">{tMsg(error)}</p>
                  ) : (
                    <dl className={`grid grid-cols-1 gap-x-3 gap-y-1 text-zinc-800 dark:text-zinc-200 ${keys.length === 4 ? "@lg:grid-cols-2 @3xl:grid-cols-4" : "@lg:grid-cols-3"}`}>
                      {keys.map((tag) => (
                        <div className="min-w-0" key={tag}>
                          <dt className="mb-0.5 font-mono text-caption text-zinc-600 [overflow-wrap:anywhere] dark:text-zinc-400">{tag}</dt>
                          <dd className="whitespace-pre-wrap text-sm [overflow-wrap:anywhere]" data-testid={`intl-export-${tag}`}>
                            {tags[tag] ? tags[tag].map((value, i) => <div key={i}>{value}</div>)
                              : <span className="text-zinc-500 dark:text-zinc-400">{t("intlReview.exportOmitted")}</span>}
                          </dd>
                        </div>
                      ))}
                    </dl>
                  )}
                </div>
              ))}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function IntlExportPreview({ albumId, name, body, trackLabel, hasAlternate }: {
  albumId: number;
  name: string;
  hasAlternate: boolean;
  body: IntlExportPreviewRequest;
  trackLabel: (id: number) => string;
}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  if (!hasAlternate && !open) return null;
  return (
    <details className="mt-1 text-xs text-zinc-600 dark:text-zinc-400" data-testid="intl-export-preview" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary className="cursor-pointer text-indigo-700 dark:text-indigo-300" aria-label={t("intlReview.exportPreviewFor", { name })}>
        {t("intlReview.exportPreview")}
      </summary>
      {open && <IntlExportedTags albumId={albumId} body={body} trackLabel={trackLabel} />}
    </details>
  );
}
