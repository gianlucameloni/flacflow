import { useState } from "react";
import type { DestinationConfig, EncoderProfile } from "../api/types";
import { useT } from "../i18n";
import { buildDiskPreview, type SampleId } from "./exportTagPreviewModel";

export interface PeerDestination {
  label: string;
  ext: string;
  id3Version?: EncoderProfile["id3_version"];
  config: DestinationConfig;
}

export function ExportTagPreview({
  ext,
  config,
  id3Version,
  intlFormat,
  backendExample,
  loading,
  error,
  peers = [],
}: {
  ext: string;
  config: DestinationConfig;
  id3Version?: EncoderProfile["id3_version"];
  intlFormat?: string;
  backendExample?: { tags: Record<string, string[]>; path: string | null } | null;
  loading?: boolean;
  error?: string | null;
  peers?: PeerDestination[];
}) {
  const t = useT();
  const [sampleId, setSampleId] = useState<SampleId>("default");
  const preview = buildDiskPreview({
    config,
    ext,
    id3Version,
    intlFormat,
    sampleId,
    backendExample: sampleId === "default" ? backendExample : null,
  });

  const sampleButtons: readonly [SampleId, string][] = [
    ["default", t("exportPreview.sample.default")],
    ["collab", t("exportPreview.sample.collab")],
    ["mono", t("exportPreview.sample.mono")],
  ];

  const containerTag =
    ext === "mp3"
      ? `ID3v${id3Version ?? "2.4"}`
      : ext === "m4a"
        ? "MP4"
        : "Vorbis"; // i18n-ignore

  return (
    <div
      className="space-y-2.5 rounded-panel border border-zinc-200/80 bg-zinc-50/80 p-3 text-xs dark:border-zinc-700/80 dark:bg-zinc-900/50"
      data-testid={`intl-example-${ext}`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-semibold text-zinc-800 dark:text-zinc-100">
          {t("exportPreview.heading")}{" "}
          <span className="font-mono font-normal text-zinc-500 dark:text-zinc-400">· {containerTag}</span>
        </p>
        <div className="flex flex-wrap gap-1" role="group" aria-label={t("exportPreview.sampleGroup")}>
          {sampleButtons.map(([id, label]) => (
            <button
              key={id}
              type="button"
              data-testid={`export-preview-sample-${ext}-${id}`}
              aria-pressed={sampleId === id}
              onClick={() => setSampleId(id)}
              className={`rounded-full border px-2 py-0.5 text-caption font-medium transition ${
                sampleId === id
                  ? "border-indigo-500/50 bg-indigo-500/15 text-indigo-700 dark:text-indigo-200"
                  : "border-zinc-300/70 text-zinc-600 hover:border-zinc-400 dark:border-zinc-700 dark:text-zinc-300"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {loading && sampleId === "default" && !backendExample && (
        <p className="text-zinc-500 dark:text-zinc-400">{t("common.loading")}</p>
      )}
      {error && <p className="text-red-700 dark:text-red-400">{error}</p>}

      <dl className="grid grid-cols-[max-content_1fr] items-baseline gap-x-3 gap-y-1.5 font-mono">
        {preview.tags.map((row) => (
          <div key={row.key} className="contents" data-tag={row.key}>
            <dt className="text-zinc-500 dark:text-zinc-400">
              <span>{row.key}</span>
              <span className="ml-1.5 text-[10px] opacity-70">{row.frame}</span>
            </dt>
            <dd className="min-w-0 break-words">
              {row.values.length > 1 ? (
                <span className="inline-flex flex-wrap gap-1">
                  {row.values.map((val, idx) => (
                    <span
                      key={idx}
                      className="rounded-chip border border-zinc-300/80 bg-white/80 px-1.5 py-0.5 font-sans text-zinc-900 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-100"
                    >
                      {val}
                    </span>
                  ))}
                </span>
              ) : (
                <span
                  className={
                    row.kind === "orig"
                      ? "font-sans text-green-700 dark:text-green-300"
                      : row.kind === "primary"
                        ? "font-sans font-medium text-zinc-900 dark:text-zinc-100"
                        : "font-sans text-zinc-800 dark:text-zinc-200"
                  }
                >
                  {row.values[0]}
                </span>
              )}
            </dd>
          </div>
        ))}
      </dl>

      <p className="border-t border-zinc-200/70 pt-2 dark:border-zinc-700/70">
        <span className="block text-zinc-500 dark:text-zinc-400">{t("exportSettings.intlExamplePath")}</span>
        {preview.path ? (
          <code className="break-all" data-testid={`intl-example-path-${ext}`}>
            {preview.path}
          </code>
        ) : (
          t("exportSettings.intlExampleNoPath")
        )}
      </p>

      {preview.monolingual && (
        <p className="rounded-chip bg-green-500/10 px-2 py-1 text-green-800 dark:text-green-300">
          {t("exportPreview.monolingualNote")}
        </p>
      )}
      {preview.warnings.map((code) => (
        <p key={code} className="rounded-chip bg-amber-500/10 px-2 py-1 text-amber-800 dark:text-amber-300">
          {t(`exportPreview.warn.${code}`)}
        </p>
      ))}

      {peers.length > 0 && (
        <div className="border-t border-zinc-200/70 pt-2 dark:border-zinc-700/70" data-testid={`export-preview-compare-${ext}`}>
          <p className="mb-1.5 font-medium text-zinc-600 dark:text-zinc-300">{t("exportPreview.compare")}</p>
          <div className="grid gap-1.5 sm:grid-cols-2">
            {peers.map((peer) => {
              const peerRes = buildDiskPreview({
                config: peer.config,
                ext: peer.ext,
                id3Version: peer.id3Version,
                intlFormat,
                sampleId,
              });
              const titleRow = peerRes.tags.find((r) => r.key === "TITLE");
              const origRow = peerRes.tags.find((r) => r.key === "TITLE_ORIGINAL" || r.key === "TITLE_INTL");
              const artistsRow = peerRes.tags.find((r) => r.key === "ARTISTS");
              return (
                <div
                  key={peer.label}
                  className="rounded-chip border border-zinc-200/80 bg-white/60 px-2 py-1.5 dark:border-zinc-700/80 dark:bg-zinc-800/50"
                >
                  <div className="font-semibold text-zinc-700 dark:text-zinc-200">{peer.label}</div>
                  <div className="truncate">
                    <code className="mr-1 opacity-70">{titleRow?.frame === "Vorbis" ? "TITLE" : titleRow?.frame}</code>
                    {titleRow?.values.join(", ")}
                  </div>
                  {origRow && (
                    <div className="truncate text-green-700 dark:text-green-300">
                      <code className="mr-1 opacity-75">{origRow.key}</code>
                      {origRow.values[0]}
                    </div>
                  )}
                  <div className="truncate text-zinc-500 dark:text-zinc-400">
                    <code className="mr-1 opacity-75">{"ARTISTS"}</code>
                    {artistsRow ? artistsRow.values.join(" · ") : "—"}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
