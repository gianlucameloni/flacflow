import { useSearch } from "@tanstack/react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Copy, Folder, Lock, Plus, Trash2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import { AAC_DEFAULT_BITRATE, type ChecksumMode, EXTRA_EXTENSIONS, type ExtraExtension, OPUS_DEFAULT_BITRATE, destLabel } from "../api/types";
import type { DestinationConfig, EncoderProfile, ExportProfile, FlacConfig, FlacLiteConfig, ExportProfileInput, ExportSettings as Settings, IntlTitleMode, Mp3Config, OpusConfig } from "../api/types";
import { formatCodes, parseCodes } from "./replacementCodes";
import { ConfirmDialog } from "./ConfirmDialog";
import { FolderArtwork, JpegQuality, TargetSettings, folderValid, targetValid } from "./TargetSettings";
import { ExportFolderPicker } from "./ExportFolderPicker";
import { ExportTagPreview, type PeerDestination } from "./ExportTagPreview";
import { INTL_PRESETS } from "./exportTagPreviewModel";
import { NamingPresets } from "./NamingPresets";
import { StarterExportProfiles } from "./StarterExportProfiles";
import { TemplateFunctionsHelp } from "./TemplateFunctionsHelp";
import { TemplatePreviewList } from "./TemplatePreviewList";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Field } from "./ui/Field";
import { EmptyState } from "./ui/EmptyState";
import { usePersistentState } from "../hooks/usePersistentState";
import { useFormGuard, useLeave } from "../hooks/useUnsaved";
import { Link } from "@tanstack/react-router";
import { IntlFormatCard } from "./GeneralSections";
import { SectionShell, SettingsLink, useGeneral } from "./SettingsShell";
import { useT } from "../i18n";
import { comparablePath, isAbsolutePath, siblingPath } from "../nativePaths";
import { QueryState } from "./ui/QueryState";
import { ResetButton } from "./ui/ResetButton";


function Help() {
  const t = useT();
  return (
    <div className="space-y-1">
      <p className="text-xs text-zinc-500 dark:text-zinc-400">
        {t.rich("exportSettings.templateHelp", {
          album: <code>{"{album}"}</code>,
          track: <code>{"{track:02}"}</code>,
          alt: <code>{"{albumartist|artist}"}</code>,
          cond1: <code>{"{year?[{year}] }"}</code>,
          cond2: <code>{"{!multidisc?…}"}</code>,
        })}
      </p>
      <TemplateFunctionsHelp />
    </div>
  );
}

function errMsg(e: unknown) {
  return e instanceof Error ? e.message : String(e);
}

// ------------------------------------------------------------------ export profiles

const primaryOptions = ["original", "international", "combined"] as const;
const preserveOptions = ["none", "alternative", "both"] as const;
type PrimaryNames = typeof primaryOptions[number];
type PreservedNames = typeof preserveOptions[number];

const intlModes: Record<PrimaryNames, Record<PreservedNames, IntlTitleMode>> = {
  original: { none: "off", alternative: "keep", both: "off_both" },
  international: { none: "intl", alternative: "intl_keep", both: "intl_both" },
  combined: { none: "compose", alternative: "compose_keep", both: "compose_both" },
};

function IntlNamesField({ mode, onChange, ext, config, id3Version, open, intlFormat, peers }: {
  mode: IntlTitleMode;
  onChange: (mode: IntlTitleMode) => void;
  ext: string;
  config: DestinationConfig;
  id3Version?: EncoderProfile["id3_version"];
  open: boolean;
  intlFormat?: string;
  peers?: PeerDestination[];
}) {
  const t = useT();
  const primary = primaryOptions.find((key) => Object.values(intlModes[key]).includes(mode)) ?? "combined";
  const preserve = preserveOptions.find((key) => intlModes[primary][key] === mode) ?? "none";
  const fileExt = ext === "flac_lite" ? "flac" : ext;
  const [debounced, setDebounced] = useState(config.template);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(config.template), 250);
    return () => clearTimeout(timer);
  }, [config.template]);
  const example = useQuery({
    queryKey: ["template-intl-example", debounced, fileExt, mode, intlFormat],
    queryFn: () => api.templateIntlExample({ template: debounced, ext: fileExt, intl_titles: mode }),
    enabled: open,
  });
  return (
    <fieldset className="space-y-2.5">
      <legend className="mb-1 text-sm font-medium">{t("exportSettings.intlTitles")}</legend>
      <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("exportSettings.intlTitlesHint")}</p>
      <div className="grid max-w-2xl gap-2 sm:grid-cols-2" role="group" aria-label={t("exportPreview.presetsLabel")}>
        {INTL_PRESETS.map((preset) => {
          const active = mode === preset;
          return (
            <button
              key={preset}
              type="button"
              data-testid={`intl-preset-${ext}-${preset}`}
              aria-pressed={active}
              onClick={() => onChange(preset)}
              className="choice-card text-xs"
            >
              <strong className="block">{t(`exportPreview.preset.${preset}`)}</strong>
              <span className="mt-0.5 block text-caption opacity-80">{t(`exportPreview.presetHelp.${preset}`)}</span>
            </button>
          );
        })}
      </div>
      <div className="grid max-w-xl gap-2 sm:grid-cols-2">
        <Field label={t("exportSettings.intlPrimary")}>
          <select className="input" data-testid={`intl-primary-${ext}`} value={primary} onChange={(e) => onChange(intlModes[e.target.value as PrimaryNames][preserve])}>
            {primaryOptions.map((option) => <option key={option} value={option}>{t(`exportSettings.intlPrimary.${option}`)}</option>)}
          </select>
        </Field>
        <Field label={t("exportSettings.intlPreserve")}>
          <select className="input" data-testid={`intl-preserve-${ext}`} value={preserve} onChange={(e) => onChange(intlModes[primary][e.target.value as PreservedNames])}>
            {preserveOptions.map((option) => <option key={option} value={option}>{t(`exportSettings.intlPreserve.${option}`)}</option>)}
          </select>
        </Field>
      </div>
      <ExportTagPreview
        ext={ext}
        config={config}
        id3Version={id3Version}
        intlFormat={intlFormat}
        backendExample={example.data}
        loading={open && example.isPending}
        error={example.error ? errMsg(example.error) : null}
        peers={peers}
      />
    </fieldset>
  );
}

function ArtistOutputField({ ext, config, onChange, id3Version }: {
  ext: string;
  config: DestinationConfig;
  onChange: (patch: Partial<DestinationConfig>) => void;
  id3Version?: EncoderProfile["id3_version"];
}) {
  const t = useT();
  const mode = config.artist_mode ?? "credit_list";
  const legacy = id3Version === "2.3";
  const separator = config.artist_separator ?? "";
  return (
    <div className="space-y-2 rounded-control border border-zinc-200 p-3 text-xs dark:border-zinc-700" data-testid={`artist-output-${ext}`}>
      <Field label={t("artistOut.title")}>
        <select className="input" value={mode} onChange={(e) => onChange({ artist_mode: e.target.value as DestinationConfig["artist_mode"] })}>
          {(["credit_list", "credit_only", "primary_list", "keep"] as const).map((m) => (
            <option key={m} value={m} disabled={legacy && m === "primary_list"}>{t(`artistOut.${m}`)}</option>
          ))}
        </select>
      </Field>
      <p className="text-zinc-600 dark:text-zinc-400">{t(`artistOut.help.${mode}`)}</p>
      {legacy && <p>{t("be.profile.artist_requires_v24")}</p>}
      {mode === "credit_list" && legacy && (
        <Field label={t("artistOut.separator")} hint={t("artistOut.legacy")}>
          <input className="input font-mono" maxLength={32} placeholder="; " value={separator}
            onChange={(e) => onChange({ artist_separator: e.target.value })} />
        </Field>
      )}
      {mode !== "keep" && (
        <div className="space-y-1">
          <div className="text-zinc-600 dark:text-zinc-400">{t("artistOut.example")}{id3Version && t("artistOut.idVersion", { version: id3Version })}</div>
          {mode !== "primary_list" && <div><code>{t("artistOut.tag")}</code>　{t("artistOut.display")}</div>}
          {((mode === "primary_list" && !legacy) || (mode === "credit_list" && (!legacy || separator))) && (
            <div className="flex flex-wrap items-center gap-1">
              <code className="mr-2">{t(mode === "primary_list" ? "artistOut.tag" : "artistOut.plural")}</code>
              {(legacy ? [t("artistOut.first") + separator + t("artistOut.second")] : [t("artistOut.first"), t("artistOut.second")]).map((v) =>
                <span key={v} className="wrap-anywhere whitespace-pre-wrap rounded-chip bg-zinc-100 px-2 py-0.5 dark:bg-zinc-800">{v}</span>)}
            </div>
          )}
          {mode === "credit_list" && !legacy && <p className="text-zinc-600 dark:text-zinc-400">{t(ext === "m4a" ? "artistOut.mp4" : id3Version ? "artistOut.id3" : "artistOut.vorbis")}</p>}
        </div>
      )}
    </div>
  );
}

function DestinationEditor<T extends DestinationConfig>({
  title,
  ext,
  value,
  onChange,
  presets,
  roots,
  extra,
  advanced,
  id3Version,
  peers,
}: {
  id3Version?: EncoderProfile["id3_version"];
  peers?: PeerDestination[];
  title: string;
  ext: "flac" | "mp3" | "opus" | "m4a" | "flac_lite";
  value: T;
  onChange: (v: T) => void;
  presets: number[];
  roots: string[];
  /** always visible, under the cover options (codec, encoder profile, ceilings) */
  extra?: React.ReactNode;
  /** behind the per-destination «Avanzate» disclosure (in addition to ReplayGain, verify and playlist) */
  advanced?: React.ReactNode;
}) {
  const t = useT();
  const set = (patch: Partial<DestinationConfig>) => onChange({ ...value, ...patch });
  const intlTitles = value.intl_titles ?? "compose";
  const intlFormat = useGeneral().data?.intl_format;
  const [picking, setPicking] = useState(false);
  const base = value.base_path;
  const key = comparablePath(base);
  const inRoot = roots.map(comparablePath).some((root) => key === root || key.startsWith(root + "/"));
  const baseError = !isAbsolutePath(base) ? t("exportSettings.anAbsolutePath") : !inRoot ? t("exportSettings.outsideTheAllowed") : null;
  const { focus } = useSearch({ strict: false });
  const [advOpen, setAdvOpen] = usePersistentState<boolean>(`flacflow.exportAdvanced.${ext}`, false);
  useEffect(() => {
    if (focus?.split("-")[1] !== ext) return;
    const target = document.getElementById(`destination-${ext}`);
    if (target?.querySelector("details")) setAdvOpen(true);
    target?.scrollIntoView({ block: "start" });
  }, [focus, ext]);
  const phone = ext === "opus" || ext === "m4a";
  // a disabled destination is one line: its fields are not needed until it is turned on
  if (!value.enabled)
    return (
      <fieldset className="card flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5" data-testid={`dest-${ext}`}>
        <legend className="sr-only">{title}</legend>
        <label className="flex items-center gap-2 text-sm font-semibold">
          <input type="checkbox" checked={false} onChange={(e) => set({ enabled: e.target.checked })} data-testid={`dest-enable-${ext}`} aria-label={t("exportSettings.enabledByDefaultNamed", { title })} />
          {title}
        </label>
        <span className="text-xs text-zinc-500 dark:text-zinc-400">{t("exportSettings.destOff")}</span>
      </fieldset>
    );
  return (
    <fieldset id={`destination-${ext}`} className="card min-w-0 space-y-3 p-4" data-testid={`dest-${ext}`}>
      <legend className="sr-only">{title}</legend>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={value.enabled} onChange={(e) => set({ enabled: e.target.checked })} data-testid={`dest-enable-${ext}`} aria-label={t("exportSettings.enabledByDefaultNamed", { title })} />
        <span className="text-sm font-semibold">{title}</span>
        <span className="text-xs text-zinc-500 dark:text-zinc-400">{t("exportSettings.enabledByDefault")}</span>
      </label>
      <Field label={t("exportSettings.baseFolder")}>
        <div className="flex gap-2">
          <input
            className="input min-w-0 flex-1 font-mono"
            data-testid={`base-path-${ext}`}
            spellCheck={false}
            value={value.base_path}
            onChange={(e) => set({ base_path: e.target.value })}
            aria-label={t("exportSettings.baseFolderOf", { title })}
          />
          <Button className="whitespace-nowrap" icon={Folder} data-testid={`pick-base-${ext}`} onClick={() => setPicking(true)}>
            {t("common.browse")}
          </Button>
        </div>
        {baseError && (
          <span className="mt-1 block text-xs text-red-700 dark:text-red-400" data-testid={`base-error-${ext}`}>
            {baseError}
            {phone && base === "" && ` ${t("exportSettings.phoneChooseFolder")}`}
          </span>
        )}
      </Field>
      <ExportFolderPicker
        open={picking}
        initial={base}
        title={t("exportSettings.baseFolderOf", { title })}
        onCancel={() => setPicking(false)}
        onPick={(p) => {
          set({ base_path: p });
          setPicking(false);
        }}
      />
      <Field label={t("common.pathTemplate")}>
        <textarea
          className={`input font-mono`}
          rows={2}
          spellCheck={false}
          value={value.template}
          onChange={(e) => set({ template: e.target.value })}
          aria-label={t("exportSettings.templateOf", { title })}
        />
      </Field>
      <NamingPresets ext={ext} value={value.template} onChange={(template) => set({ template })} />
      <TemplatePreviewList template={value.template} ext={ext === "flac_lite" ? "flac" : ext} prefix={base} intlTitles={intlTitles} intlFormat={intlFormat} />
      <Field label={t("exportSettings.editions")}>
        <select className="input" data-testid={`edition-mode-${ext}`} value={value.edition_folders ?? "off"}
          onChange={(e) => set({ edition_folders: e.target.value as DestinationConfig["edition_folders"] })}>
          <option value="off">{t("exportSettings.templateOnly")}</option>
          <option value="compact">{t("exportSettings.sourceEdition", { example: "[24bit-96kHz]" })}</option>
          <option value="raw">{t("exportSettings.sourceEditionRaw")}</option>
        </select>
      </Field>
      {value.edition_folders && value.edition_folders !== "off" && (
        <div className="flex flex-wrap gap-3">
          {([
            ["edition_mastering", "exportSettings.mastering"],
            ["edition_catalog", "exportSettings.catalog"],
            ["edition_country", "exportSettings.country"],
            ["edition_provider", "exportSettings.addProvider"],
            ["edition_omit_standard", "exportSettings.omitStandard"],
          ] as const).map(([key, label]) => (
            <label key={key} className="flex items-center gap-2 text-sm">
              <input type="checkbox" data-testid={`${key}-${ext}`} checked={!!value[key]}
                onChange={(e) => set({ [key]: e.target.checked })} />
              {t(label)}
            </label>
          ))}
        </div>
      )}
      <TargetSettings value={value} onChange={set} ext={ext} />
      {!value.usb && <>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label={t("common.cover")}>
          <select className="input" data-testid={`cover-mode-${ext}`} value={value.cover_mode} onChange={(e) => set({ cover_mode: e.target.value as "source" | "max" })}>
            <option value="source">{t("exportSettings.sameAsSource")}</option>
            <option value="max">{t("exportSettings.maximumSize")}</option>
          </select>
        </Field>
        <Field label={t("exportSettings.maximumSidePx")}>
          <select className="input" disabled={value.cover_mode !== "max"} value={value.cover_max_px} onChange={(e) => set({ cover_max_px: Number(e.target.value) })}>
            {[...new Set([...presets, value.cover_max_px])].sort((a, b) => a - b).map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </select>
        </Field>
        {value.cover_mode === "max" && <JpegQuality value={value} onChange={set} ext={ext} />}
      </div>
      <p className="-mt-1 text-xs text-zinc-500 dark:text-zinc-400" data-testid={`jpeg-quality-help-${ext}`}>
        {value.cover_mode === "source" ? t("exportSettings.sourceHelp") : t("exportSettings.jpegQualityHelp")}
      </p>
      </>}
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" data-testid={`cover-jpg-${ext}`} checked={value.cover_jpg} onChange={(e) => set({ cover_jpg: e.target.checked,
          folder_cover: folderValid(value.folder_cover) ? value.folder_cover : null })} />
        {t.rich("exportSettings.writeCoverJpg", { name: <code>cover.jpg</code> })}
      </label>
      {value.cover_jpg && <FolderArtwork value={value} onChange={set} ext={ext} />}
      {extra}
      <details open={advOpen} onToggle={(e) => setAdvOpen((e.currentTarget as HTMLDetailsElement).open)} data-testid={`advanced-${ext}`} className="group rounded-control border border-zinc-200 dark:border-zinc-700">
        <summary className="flex cursor-pointer select-none items-center gap-1 rounded-chip px-3 py-2 text-sm font-medium" aria-label={t("exportSettings.advancedOf", { title })}>
          {t("exportSettings.advanced")}
        </summary>
        <div className="space-y-3 border-t border-zinc-200 p-3 dark:border-zinc-700">
          <Field label="ReplayGain">
            <select
              className="input max-w-72"
              data-testid="replaygain-select"
              value={value.replaygain ?? "off"}
              onChange={(e) => set({ replaygain: e.target.value as "off" | "track" | "album" })}
            >
              <option value="off">{t("exportSettings.off")}</option>
              <option value="track">{t("common.track")}</option>
              <option value="album">{t("exportSettings.trackAlbum")}</option>
            </select>
          </Field>
          {(value.replaygain ?? "off") !== "off" && (
            <p className="text-xs text-zinc-500 dark:text-zinc-400" data-testid="replaygain-help">
              {t("exportSettings.rgHelp1")}
              {value.replaygain === "album" && t("exportSettings.theAlbumIs")}{" "}
              {t("exportSettings.rgHelp2", { extra: value.replaygain === "track" ? t("exportSettings.includingAlbumLevel") : "" })}
            </p>
          )}
          <label className="flex items-center gap-2 text-sm" title={t("exportSettings.reReadsEvery")}>
            <input type="checkbox" data-testid="verify-toggle" checked={value.verify} onChange={(e) => set({ verify: e.target.checked })} />
            {t("exportSettings.verifyEachFile")}
          </label>
          <label className="flex items-center gap-2 text-sm" title={t("exportSettings.oneM3u8File")}>
            <input type="checkbox" data-testid={`playlist-toggle-${ext}`} checked={value.playlist ?? false} onChange={(e) => set({ playlist: e.target.checked })} />
            {t.rich("exportSettings.writePlaylist", { ext: <code>.m3u8</code> })}
          </label>
          <label className="flex items-start gap-2 text-sm" title={t("exportSettings.lrcHint")}>
            <input type="checkbox" className="mt-1" data-testid={`lrc-toggle-${ext}`} checked={value.lrc ?? true} onChange={(e) => set({ lrc: e.target.checked })} />
            <span>
              {t("exportSettings.writeLrc")}
              <span className="block text-xs text-zinc-500 dark:text-zinc-400">{t("exportSettings.lrcHint")}</span>
            </span>
          </label>
          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" className="mt-1" data-testid={`work-title-${ext}`} checked={value.compose_work_title ?? false}
              onChange={(e) => set({ compose_work_title: e.target.checked })} />
            <span>
              {t("exportSettings.workTitle")}
              <span className="block text-xs text-zinc-500 dark:text-zinc-400">{t("exportSettings.workHelp")}</span>
            </span>
          </label>
          <ArtistOutputField ext={ext} config={value} onChange={set} id3Version={id3Version} />
          <IntlNamesField mode={intlTitles} onChange={(intl_titles) => set({ intl_titles })} ext={ext} config={value} id3Version={id3Version} open={advOpen} intlFormat={intlFormat} peers={peers} />
          <p className="-mt-1 text-xs">
            <SettingsLink group="export" section="names" testId={`intl-format-link-${ext}`}>
              {t("settingsSec.titlesFormatLink")}
            </SettingsLink>
          </p>
          {advanced}
        </div>
      </details>
    </fieldset>
  );
}

/** Checksum files per album folder (FLAC and Reduced FLAC, DESIGN 17.9): off by default, a help line only when on. */
function ChecksumField({ value, onChange, id }: { value: ChecksumMode; onChange: (v: ChecksumMode) => void; id: string }) {
  const t = useT();
  const mode = value ?? "none";
  return (
    <div className="space-y-1">
      <Field label={t("exportSettings.checksums")} className="max-w-72">
        <select className="input" data-testid={`checksums-${id}`} value={mode} onChange={(e) => onChange(e.target.value as ChecksumMode)}>
          <option value="none">{t("exportSettings.checksumNone")}</option>
          <option value="ffp">{t("exportSettings.checksumFfp")}</option>
          <option value="md5">{t("exportSettings.checksumMd5")}</option>
          <option value="both">{t("exportSettings.checksumBoth")}</option>
        </select>
      </Field>
      {mode !== "none" && (
        <p className="text-xs text-zinc-500 dark:text-zinc-400" data-testid={`checksums-help-${id}`}>
          {t("exportSettings.checksumsHelp")}
        </p>
      )}
    </div>
  );
}

const PHONE_CODECS = (t: ReturnType<typeof useT>) => (
  <>
    <option value="opus">{t("exportSettings.opusOpus")}</option>
    <option value="aac">{t("exportSettings.aacM4a")}</option>
    <option value="alac">{t("exportSettings.alacM4a")}</option>
  </>
);

/** Codec, mode and bitrate of the phone destination (no shared encoder profile): always visible. */
function PhoneExtras({ value, onChange }: { value: OpusConfig; onChange: (v: OpusConfig) => void }) {
  const t = useT();
  const aac = value.codec === "aac";
  const alac = value.codec === "alac";
  const setCodec = (codec: "opus" | "aac" | "alac") =>
    onChange({
      ...value,
      codec,
      // the default of each codec follows the switch while the value is still the other one's default
      mode: codec === "opus" ? "vbr" : "cbr",
      bitrate: value.bitrate === (codec === "opus" ? AAC_DEFAULT_BITRATE : OPUS_DEFAULT_BITRATE) ? (codec === "opus" ? OPUS_DEFAULT_BITRATE : AAC_DEFAULT_BITRATE) : value.bitrate,
    });
  const codec = (
    <Field label={t("exportSettings.codec")} className={alac ? "max-w-72" : ""}>
      <select className="input" data-testid="opus-codec" value={value.codec} onChange={(e) => setCodec(e.target.value as "opus" | "aac" | "alac")}>
        {PHONE_CODECS(t)}
      </select>
    </Field>
  );
  if (alac)
    return (
      <div className="space-y-2" data-testid="opus-extras">
        {codec}
        <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("exportSettings.alacHelp")} {t("exportSettings.extrasNotCopied")}</p>
      </div>
    );
  return (
    <div className="space-y-2" data-testid="opus-extras">
      <div className="grid gap-3 sm:grid-cols-3">
        {codec}
        <Field label={t("common.mode")}>
          <select className="input" data-testid="opus-mode" value={value.mode} onChange={(e) => onChange({ ...value, mode: e.target.value as "vbr" | "cbr" })}>
            <option value="vbr">VBR</option>
            <option value="cbr">CBR</option>
          </select>
        </Field>
        {aac && value.mode === "vbr" ? (
          <Field label={t("exportSettings.vbrQuality0")}>
            <input type="number" step={0.1} min={0.1} max={2} className="input" value={value.aac_quality} onChange={(e) => onChange({ ...value, aac_quality: Math.max(0.1, Math.min(2, Number(e.target.value) || 1)) })} />
          </Field>
        ) : (
          <Field label={t("exportSettings.bitrateKbps")}>
            <input type="number" min={aac ? 32 : 6} max={aac ? 512 : 510} className="input" data-testid="opus-bitrate" value={value.bitrate} onChange={(e) => onChange({ ...value, bitrate: Number(e.target.value) || (aac ? AAC_DEFAULT_BITRATE : OPUS_DEFAULT_BITRATE) })} />
          </Field>
        )}
      </div>
      <p className="text-xs text-zinc-500 dark:text-zinc-400">
        {aac ? t("exportSettings.ffmpegNativeAac") : t("exportSettings.libopusVbr160")} {t("exportSettings.extrasNotCopied")}
      </p>
    </div>
  );
}

/** ALAC limits (advanced): only for the lossless phone codec. */
function PhoneAdvanced({ value, onChange }: { value: OpusConfig; onChange: (v: OpusConfig) => void }) {
  const t = useT();
  if (value.codec !== "alac") return null;
  return (
    <div className="flex flex-wrap gap-x-6 gap-y-1" data-testid="alac-limits">
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" data-testid="alac-limit-rate" checked={value.limit_rate ?? false} onChange={(e) => onChange({ ...value, limit_rate: e.target.checked })} />
        {t("exportSettings.maximumFrequency44")}
      </label>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" data-testid="alac-limit-depth" checked={value.limit_depth ?? false} onChange={(e) => onChange({ ...value, limit_depth: e.target.checked })} />
        {t("exportSettings.maximumDepth16")}
      </label>
    </div>
  );
}

/** FLAC ridotto: the ceilings that define the destination stay visible. */
function FlacLiteExtras({ value, onChange }: { value: FlacLiteConfig; onChange: (v: FlacLiteConfig) => void }) {
  const t = useT();
  return (
    <div className="flex flex-wrap gap-x-6 gap-y-1" data-testid="flac-lite-extras">
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" data-testid="lite-limit-rate" checked={value.limit_rate} onChange={(e) => onChange({ ...value, limit_rate: e.target.checked })} />
        {t("exportSettings.maximumFrequency44")}
      </label>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" data-testid="lite-limit-depth" checked={value.limit_depth} onChange={(e) => onChange({ ...value, limit_depth: e.target.checked })} />
        {t("exportSettings.maximumDepth16")}
      </label>
    </div>
  );
}

function FlacLiteAdvanced({ value, onChange }: { value: FlacLiteConfig; onChange: (v: FlacLiteConfig) => void }) {
  const t = useT();
  return (
    <div className="space-y-2">
      <Field label={t("exportSettings.compressionLevel0")} className="max-w-48">
        <input
          type="number"
          min={0}
          max={8}
          className="input"
          data-testid="lite-compression"
          value={value.compression}
          onChange={(e) => onChange({ ...value, compression: Math.max(0, Math.min(8, Math.round(Number(e.target.value)) || 0)) })}
        />
      </Field>
      <ChecksumField id="flac_lite" value={value.checksums} onChange={(checksums) => onChange({ ...value, checksums })} />
      <label className="flex items-center gap-2 text-sm" title={t("exportSettings.fillMd5Help")}>
        <input type="checkbox" data-testid="lite-fill-md5" checked={value.fill_md5 ?? true} onChange={(e) => onChange({ ...value, fill_md5: e.target.checked })} />
        {t("exportSettings.fillMd5")}
      </label>
      <p className="text-xs text-zinc-500 dark:text-zinc-400">
        {t.rich("exportSettings.liteHelp", { cmd: <code>flac -t</code> })}
      </p>
    </div>
  );
}

function FlacExtras({ value, onChange }: { value: FlacConfig; onChange: (v: FlacConfig) => void }) {
  const t = useT();
  const exts = value.extra_exts ?? [];
  const toggle = (e: ExtraExtension) =>
    onChange({ ...value, extra_exts: EXTRA_EXTENSIONS.filter((x) => (x === e ? !exts.includes(e) : exts.includes(x))) });
  return (
    <div className="space-y-2" data-testid="flac-extras">
      <label className="flex items-center gap-2 text-sm" title={t("exportSettings.bookletsAndOther")}>
        <input type="checkbox" data-testid="extra-files-toggle" checked={value.extra_files ?? true} onChange={(e) => onChange({ ...value, extra_files: e.target.checked })} />
        {t("exportSettings.copyExtraFiles")}
      </label>
      {(value.extra_files ?? true) && (
        <div className="ml-6 space-y-1">
          <div className="flex flex-wrap gap-x-4 gap-y-1">
            {EXTRA_EXTENSIONS.map((e) => (
              <label key={e} className="flex items-center gap-1 text-sm">
                <input type="checkbox" data-testid={`extra-ext-${e}`} checked={exts.includes(e)} onChange={() => toggle(e)} />
                .{e}
              </label>
            ))}
          </div>
          <p className="text-xs text-zinc-500 dark:text-zinc-400">
            {t.rich("exportSettings.extrasHelp", { name: <code>cover.jpg</code> })}
          </p>
        </div>
      )}
      <label className="flex items-center gap-2 text-sm" title={t("exportSettings.fillMd5Help")}>
        <input type="checkbox" data-testid="fill-md5-toggle" checked={value.fill_md5 ?? true} onChange={(e) => onChange({ ...value, fill_md5: e.target.checked })} />
        {t("exportSettings.fillMd5")}
      </label>
      <label className="flex items-center gap-2 text-sm" title={t("exportSettings.providerSourceFolder")}>
        <input type="checkbox" data-testid="manifest-toggle" checked={value.manifest ?? false} onChange={(e) => onChange({ ...value, manifest: e.target.checked })} />
        {t.rich("exportSettings.writeManifest", { name: <code>flacflow.json</code> })}
      </label>
      <ChecksumField id="flac" value={value.checksums} onChange={(checksums) => onChange({ ...value, checksums })} />
    </div>
  );
}

function ProfileEditor({ profile, encoders, settings }: { profile: ExportProfile; encoders: EncoderProfile[]; settings: Settings }) {
  const t = useT();
  const qc = useQueryClient();
  const input = (): ExportProfileInput => ({ name: profile.name, flac: profile.flac, mp3: profile.mp3, opus: profile.opus, flac_lite: profile.flac_lite });
  const [draft, setDraft] = useState<ExportProfileInput>(input);
  const [confirmDelete, setConfirmDelete] = useState(false);
  useEffect(() => setDraft(input()), [profile]); // eslint-disable-line react-hooks/exhaustive-deps
  const dirty = JSON.stringify(draft) !== JSON.stringify(input());
  const inv = () => void qc.invalidateQueries({ queryKey: ["export-profiles"] });
  const save = useMutation({
    mutationFn: () => api.updateExportProfile(profile.id, draft),
    onSuccess: () => {
      toast(t("exportSettings.profileSaved"));
      inv();
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  useFormGuard({
    id: `profile:${profile.id}`,
    label: t("exportSettings.exportProfileNamed", { name: profile.name }),
    dirty,
    saving: save.isPending,
    valid: !!draft.name.trim() && [draft.flac, draft.mp3, draft.opus, draft.flac_lite].every(targetValid),
    save: () => save.mutateAsync(),
    discard: () => setDraft(input()),
  });
  const dup = useMutation({ mutationFn: () => api.duplicateExportProfile(profile.id), onSuccess: inv });
  const del = useMutation({
    mutationFn: () => api.deleteExportProfile(profile.id),
    onSuccess: (r) => {
      setConfirmDelete(false);
      inv();
      if (r.auto_disabled.length > 0) {
        void qc.invalidateQueries({ queryKey: ["providers"] });
        toast(t("exportSettings.autoDisabledFor", { list: r.auto_disabled.join(", ") }));
      }
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  const rootPaths = settings.roots.map((r) => r.path);
  return (
    <div className="space-y-4">
      <div className="card flex flex-wrap items-end gap-3 p-4">
        <Field label={t("exportSettings.profileName")} className="min-w-[min(12rem,100%)] flex-1">
          <input className="input" value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
        </Field>
        <Button icon={Copy} disabled={dirty} title={dirty ? t("exportSettings.saveBeforeDuplicating") : ""} onClick={() => dup.mutate()}>
          {t("common.duplicate")}
        </Button>
        <Button variant="danger-ghost" icon={Trash2} onClick={() => setConfirmDelete(true)}>
          {t("exportSettings.deleteProfile")}
        </Button>
      </div>
      <div className="space-y-1 text-xs text-zinc-500 dark:text-zinc-400" data-testid="export-roots">
        <p>
          {t.rich("exportSettings.allowedRoots", {
            env: <code>FLACFLOW_EXPORT_ROOTS</code>,
            roots: settings.roots.map((r, i) => (
              <span key={r.path}>
                {i > 0 && ", "}
                <code className="break-all">{r.path}</code>
              </span>
            )),
          })}
        </p>
        {settings.roots.filter((r) => r.error).map((r) => (
          <p key={r.path} className="flex items-center gap-1 text-red-700 dark:text-red-400">
            <X size={12} aria-hidden /> {r.path}: {t.msg(r.error)}
          </p>
        ))}
        {settings.roots.filter((r) => !r.error && r.warning).map((r) => (
          <p key={r.path} className="flex items-start gap-1 text-amber-700 dark:text-amber-400" data-testid="export-root-warning">
            <AlertTriangle size={12} aria-hidden className="mt-0.5 shrink-0" /> {r.path}: {t.msg(r.warning)}
          </p>
        ))}
      </div>
      <Help />
      {(() => {
        const mp3Id3 = encoders.find((e) => e.id === draft.mp3.encoder_profile_id)?.id3_version ?? "2.4";
        const allPeers: PeerDestination[] = [
          ...(draft.flac.enabled ? [{ label: "FLAC", ext: "flac", config: draft.flac }] : []),
          ...(draft.mp3.enabled ? [{ label: `MP3 (ID3v${mp3Id3})`, ext: "mp3", id3Version: mp3Id3, config: draft.mp3 }] : []),
          ...(draft.opus.enabled ? [{ label: destLabel("opus", undefined, draft.opus), ext: draft.opus.codec === "opus" ? "opus" : "m4a", config: draft.opus }] : []),
          ...(draft.flac_lite.enabled ? [{ label: t("exportSettings.reducedFlac"), ext: "flac_lite", config: draft.flac_lite }] : []),
        ];
        const peersFor = (currentExt: string) => allPeers.filter((p) => p.ext !== currentExt);
        return (
          <>
            <DestinationEditor<FlacConfig>
              title="FLAC"
              ext="flac"
              value={draft.flac}
              onChange={(flac) => setDraft({ ...draft, flac })}
              presets={settings.cover_presets}
              roots={rootPaths}
              peers={peersFor("flac")}
              advanced={<FlacExtras value={draft.flac} onChange={(flac) => setDraft({ ...draft, flac })} />}
            />
            <DestinationEditor<Mp3Config>
              title="MP3"
              ext="mp3"
              id3Version={mp3Id3}
              value={draft.mp3}
              onChange={(mp3) => setDraft({ ...draft, mp3 })}
              presets={settings.cover_presets}
              roots={rootPaths}
              peers={peersFor("mp3")}
              extra={
                <Field label={t("exportSettings.encoderProfile")}>
                  <select
                    className="input"
                    value={draft.mp3.encoder_profile_id ?? ""}
                    onChange={(e) => setDraft({ ...draft, mp3: { ...draft.mp3, encoder_profile_id: e.target.value ? Number(e.target.value) : null } })}
                  >
                    <option value="">{t("common.none")}</option>
                    {encoders.map((enc) => (
                      <option key={enc.id} value={enc.id}>
                        {enc.name}
                      </option>
                    ))}
                  </select>
                </Field>
              }
            />
            <DestinationEditor<OpusConfig>
              title={destLabel("opus", undefined, draft.opus)}
              ext={draft.opus.codec === "opus" ? "opus" : "m4a"}
              value={draft.opus}
              onChange={(opus) => setDraft({ ...draft, opus })}
              presets={settings.cover_presets}
              roots={rootPaths}
              peers={peersFor(draft.opus.codec === "opus" ? "opus" : "m4a")}
              extra={<PhoneExtras value={draft.opus} onChange={(opus) => setDraft({ ...draft, opus })} />}
              advanced={<PhoneAdvanced value={draft.opus} onChange={(opus) => setDraft({ ...draft, opus })} />}
            />
            <DestinationEditor<FlacLiteConfig>
              title={t("exportSettings.reducedFlac")}
              ext="flac_lite"
              value={draft.flac_lite}
              onChange={(flac_lite) => setDraft({ ...draft, flac_lite })}
              presets={settings.cover_presets}
              roots={rootPaths}
              peers={peersFor("flac_lite")}
              extra={<FlacLiteExtras value={draft.flac_lite} onChange={(flac_lite) => setDraft({ ...draft, flac_lite })} />}
              advanced={<FlacLiteAdvanced value={draft.flac_lite} onChange={(flac_lite) => setDraft({ ...draft, flac_lite })} />}
            />
          </>
        );
      })()}
      <ConfirmDialog
        open={confirmDelete}
        title={t("settings.deleteQuestion", { name: profile.name })}
        message={t("exportSettings.theExportProfile")}
        confirmLabel={t("exportSettings.deleteProfile")}
        danger
        onConfirm={() => del.mutate()}
        onCancel={() => setConfirmDelete(false)}
      />
    </div>
  );
}

function SideList<T extends { id: number; name: string }>({
  items,
  selected,
  onSelect,
  onCreate,
  placeholder,
}: {
  items: T[];
  selected: number | null;
  onSelect: (id: number) => void;
  onCreate: (name: string) => void;
  placeholder: string;
}) {
  const t = useT();
  const [name, setName] = useState("");
  const leave = useLeave();
  return (
    <aside className="card h-fit space-y-1 p-2">
      {items.map((p) => (
        <button
          key={p.id}
          className={`block w-full rounded-control px-3 py-1.5 text-left text-sm ${
            selected === p.id ? "bg-indigo-50 font-medium text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300" : "hover:bg-zinc-100 dark:hover:bg-zinc-800"
          }`}
          onClick={() => leave(() => onSelect(p.id))}
        >
          {p.name}
        </button>
      ))}
      <form
        className="flex gap-1 pt-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) {
            onCreate(name.trim());
            setName("");
          }
        }}
      >
        <input className="input" placeholder={placeholder} aria-label={placeholder} value={name} onChange={(e) => setName(e.target.value)} />
        <Button type="submit" iconOnly icon={Plus} label={t("common.add")} disabled={!name.trim()} />
      </form>
    </aside>
  );
}

function ExportProfiles() {
  const t = useT();
  const qc = useQueryClient();
  const profiles = useQuery({ queryKey: ["export-profiles"], queryFn: api.exportProfiles });
  const encoders = useQuery({ queryKey: ["encoder-profiles"], queryFn: api.encoderProfiles });
  const settings = useQuery({ queryKey: ["export-settings"], queryFn: api.exportSettings });
  const { focus } = useSearch({ strict: false });
  const [sel, setSel] = useState<number | null>(() => Number(focus?.split("-")[0]) || null);
  const list = profiles.data ?? [];
  const current = list.find((p) => p.id === sel) ?? list[0];
  const onCreated = (profile: ExportProfile) => {
    setSel(profile.id);
    void qc.invalidateQueries({ queryKey: ["export-profiles"] });
  };
  const create = useMutation({
    mutationFn: (name: string) => {
      const base = current;
      return api.createExportProfile({
        name,
        flac: base?.flac ?? ({ enabled: true, base_path: settings.data?.default_bases.flac ?? "", template: "{artist}/{album}/{track:02}. {title}", cover_mode: "source", cover_max_px: 1000, jpeg_quality: 90, cover_jpg: false, replaygain: "off", verify: true, playlist: false, lrc: true, intl_titles: "compose", extra_files: true, extra_exts: [], manifest: false, fill_md5: true, checksums: "none" } as FlacConfig),
        mp3: base?.mp3 ?? ({ enabled: true, base_path: settings.data?.default_bases.mp3 ?? "", template: "{artist}/{album}/{track:02}. {title}", cover_mode: "max", cover_max_px: 1000, jpeg_quality: 90, cover_jpg: false, verify: true, playlist: false, lrc: true, intl_titles: "compose", encoder_profile_id: encoders.data?.[0]?.id ?? null } as Mp3Config),
        opus: base?.opus ?? ({ enabled: false, base_path: settings.data?.default_bases.opus ?? "", template: "{artist}/{album}/{track:02}. {title}", cover_mode: "source", cover_max_px: 1000, jpeg_quality: 90, cover_jpg: false, replaygain: "off", verify: true, playlist: false, lrc: true, intl_titles: "compose", codec: "opus", mode: "vbr", bitrate: OPUS_DEFAULT_BITRATE, aac_quality: 1, limit_rate: false, limit_depth: false } as OpusConfig),
        flac_lite: base?.flac_lite ?? ({ enabled: false, base_path: settings.data?.default_bases.flac_lite ?? "", template: "{artist}/{album}/{track:02}. {title}", cover_mode: "source", cover_max_px: 1000, jpeg_quality: 90, cover_jpg: false, replaygain: "off", verify: true, playlist: false, lrc: true, intl_titles: "compose", limit_rate: true, limit_depth: true, compression: 8, fill_md5: true, checksums: "none" } as FlacLiteConfig),
      });
    },
    onSuccess: onCreated,
    onError: (e) => toast(errMsg(e), "error"),
  });
  if (!profiles.data || !settings.data || !encoders.data) return <QueryState of={[profiles, settings, encoders]} />;
  return (
    <div className="space-y-4">
      <StarterExportProfiles profiles={list} encoders={encoders.data} settings={settings.data} onCreated={onCreated} />
      <div className="grid gap-4 lg:grid-cols-[220px_1fr]">
        <SideList items={list} selected={current?.id ?? null} onSelect={setSel} onCreate={(n) => create.mutate(n)} placeholder={t("exportSettings.newProfile")} />
        <section className="min-w-0">
          {current ? <ProfileEditor profile={current} encoders={encoders.data} settings={settings.data} /> : <EmptyState title={t("exportSettings.noProfiles")}>{t("exportSettings.createOneWith")}</EmptyState>}
        </section>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ encoder profiles

function lameLine(e: EncoderProfile) {
  const a = e.mode === "vbr" ? `-V ${e.vbr_quality} -b ${e.min_bitrate} -B ${e.max_bitrate}` : e.mode === "cbr" ? `--cbr -b ${e.bitrate}` : `--abr ${e.bitrate}`;
  return `lame ${a}${e.crc ? " -p" : ""}`;
}

function EncoderEditor({ profile, settings }: { profile: EncoderProfile; settings: Settings }) {
  const t = useT();
  const qc = useQueryClient();
  const [draft, setDraft] = useState<EncoderProfile>(profile);
  const [confirmDelete, setConfirmDelete] = useState(false);
  useEffect(() => setDraft(profile), [profile]);
  const dirty = JSON.stringify(draft) !== JSON.stringify(profile);
  const inv = () => void qc.invalidateQueries({ queryKey: ["encoder-profiles"] });
  const { id: _id, ...input } = draft;
  const save = useMutation({
    mutationFn: () => api.updateEncoderProfile(profile.id, input),
    onSuccess: () => {
      toast(t("exportSettings.encoderProfileSaved"));
      inv();
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  useFormGuard({
    id: `encoder:${profile.id}`,
    label: t("exportSettings.encoderProfileNamed", { name: profile.name }),
    dirty,
    saving: save.isPending,
    valid: !!draft.name.trim(),
    save: () => save.mutateAsync(),
    discard: () => setDraft(profile),
  });
  const dup = useMutation({ mutationFn: () => api.duplicateEncoderProfile(profile.id), onSuccess: inv });
  const del = useMutation({
    mutationFn: () => api.deleteEncoderProfile(profile.id),
    onSuccess: () => {
      setConfirmDelete(false);
      inv();
    },
    onError: (e) => {
      setConfirmDelete(false);
      toast(errMsg(e), "error");
    },
  });
  const set = (p: Partial<EncoderProfile>) => setDraft({ ...draft, ...p });
  const br = (value: number, onChange: (n: number) => void, label: string) => (
    <Field label={label}>
      <select className="input" value={value} onChange={(e) => onChange(Number(e.target.value))}>
        {settings.lame_bitrates.map((b) => (
          <option key={b} value={b}>
            {b} kbps
          </option>
        ))}
      </select>
    </Field>
  );
  return (
    <div className="card space-y-3 p-4">
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label={t("common.name")}>
          <input className="input" value={draft.name} onChange={(e) => set({ name: e.target.value })} />
        </Field>
        <Field label={t("common.mode")}>
          <select className="input" value={draft.mode} onChange={(e) => set({ mode: e.target.value as EncoderProfile["mode"] })}>
            <option value="vbr">VBR</option>
            <option value="cbr">CBR</option>
            <option value="abr">ABR</option>
          </select>
        </Field>
        {draft.mode === "vbr" ? (
          <Field label={t("exportSettings.vbrQualityV")}>
            <select className="input" value={draft.vbr_quality} onChange={(e) => set({ vbr_quality: Number(e.target.value) })}>
              {[0, 1, 2, 3, 4, 5, 6, 7, 8, 9].map((q) => (
                <option key={q} value={q}>
                  V{q}
                </option>
              ))}
            </select>
          </Field>
        ) : draft.mode === "cbr" ? (
          br(draft.bitrate, (n) => set({ bitrate: n }), t("exportSettings.bitrate"))
        ) : (
          <Field label={t("exportSettings.averageBitrateKbps")}>
            <input type="number" min={8} max={320} className="input" value={draft.bitrate} onChange={(e) => set({ bitrate: Number(e.target.value) })} />
          </Field>
        )}
        {draft.mode === "vbr" && br(draft.min_bitrate, (n) => set({ min_bitrate: n }), t("exportSettings.minimumBitrateB"))}
        {draft.mode === "vbr" && br(draft.max_bitrate, (n) => set({ max_bitrate: n }), t("exportSettings.maximumBitrateB"))}
        <Field label={t("exportSettings.id3v2Version")}>
          <select className="input" value={draft.id3_version} onChange={(e) => set({ id3_version: e.target.value as "2.3" | "2.4" })}>
            <option value="2.4">{t("exportSettings.24Utf")}</option>
            <option value="2.3">{t("exportSettings.23Utf")}</option>
          </select>
        </Field>
      </div>
      <div className="flex flex-wrap gap-4 text-sm">
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={draft.crc} onChange={(e) => set({ crc: e.target.checked })} /> {t.rich("exportSettings.crcOption", { flag: <code>-p</code> })}
        </label>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={draft.id3v1} onChange={(e) => set({ id3v1: e.target.checked })} /> {t("exportSettings.alsoWriteId3v1")}
        </label>
      </div>
      <p className="text-xs text-zinc-500 dark:text-zinc-400">
        {t.rich("exportSettings.lameHelp", { cmd: <code>{lameLine(draft)}</code> })}
      </p>
      <div className="flex gap-2">
        <Button icon={Copy} disabled={dirty} title={dirty ? t("exportSettings.saveBeforeDuplicating") : ""} onClick={() => dup.mutate()}>
          {t("common.duplicate")}
        </Button>
        <Button variant="danger-ghost" icon={Trash2} onClick={() => setConfirmDelete(true)}>
          {t("exportSettings.deleteProfile")}
        </Button>
      </div>
      <ConfirmDialog
        open={confirmDelete}
        title={t("settings.deleteQuestion", { name: profile.name })}
        message={t("exportSettings.aProfileUsed")}
        confirmLabel={t("exportSettings.deleteProfile")}
        danger
        onConfirm={() => del.mutate()}
        onCancel={() => setConfirmDelete(false)}
      />
    </div>
  );
}

function EncoderProfiles() {
  const t = useT();
  const qc = useQueryClient();
  const encoders = useQuery({ queryKey: ["encoder-profiles"], queryFn: api.encoderProfiles });
  const settings = useQuery({ queryKey: ["export-settings"], queryFn: api.exportSettings });
  const { focus } = useSearch({ strict: false });
  const [sel, setSel] = useState<number | null>(() => Number(focus?.split("-")[0]) || null);
  const list = encoders.data ?? [];
  const current = list.find((p) => p.id === sel) ?? list[0];
  const create = useMutation({
    mutationFn: (name: string) => {
      const { id: _id, ...base } = current ?? ({ mode: "vbr", vbr_quality: 0, min_bitrate: 64, max_bitrate: 320, bitrate: 320, crc: false, id3_version: "2.4", id3v1: false } as EncoderProfile);
      return api.createEncoderProfile({ ...base, name });
    },
    onSuccess: (p) => {
      setSel(p.id);
      void qc.invalidateQueries({ queryKey: ["encoder-profiles"] });
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  if (!settings.data) return <QueryState of={[settings]} />;
  return (
    <div className="grid gap-4 lg:@2xl:grid-cols-[220px_1fr]">
      <SideList items={list} selected={current?.id ?? null} onSelect={setSel} onCreate={(n) => create.mutate(n)} placeholder={t("exportSettings.newProfile")} />
      <section className="min-w-0">{current && <EncoderEditor profile={current} settings={settings.data} />}</section>
    </div>
  );
}

// ------------------------------------------------------------------ sanitization + general

/** Characters that are never allowed in a file name on Windows/SMB (and "/" would make a folder): the backend
 * always replaces them (core/export/profiles.py validate_replacements), so their rows can be edited, not removed. */
const MANDATORY_CHARS = ["/", "\\", ":", "*", "?", '"', "<", ">", "|"];

/** The mandatory characters first (in a fixed order), then the user's own rows as they are. */
function orderRows(table: Record<string, string>, dotsOnly: string): [string, string][] {
  const fixed = MANDATORY_CHARS.map((c): [string, string] => [c, table[c] ?? ""]);
  const extra = Object.entries(table).filter(([k]) => !MANDATORY_CHARS.includes(k));
  return [...fixed, [".", dotsOnly], ...extra];
}

// Keep the draft while typing so padding or a partial code never moves the caret.
type ReplacementRow = [original: string, replacement: string, draft?: string];

function SanitisationCard() {
  const t = useT();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["export-settings"], queryFn: api.exportSettings });
  const [rows, setRows] = useState<ReplacementRow[]>([]);
  const [dots, setDots] = useState(true);
  const [spaces, setSpaces] = useState(true);
  function reset(settings: Settings) {
    setRows(orderRows(settings.replacements, settings.dots_only));
    setDots(settings.strip_trailing_dots);
    setSpaces(settings.collapse_spaces);
  }
  useEffect(() => {
    if (q.data) {
      reset(q.data);
    }
  }, [q.data]);
  // a character listed twice: only one replacement could be saved, so the save waits until it is fixed
  const seen = new Map<string, number>();
  const scopedIndex = MANDATORY_CHARS.length;
  const globalRows = rows.filter((_, i) => i !== scopedIndex);
  for (const [k] of globalRows) if (k !== "") seen.set(k, (seen.get(k) ?? 0) + 1);
  const duplicates = new Set([...seen].filter(([, n]) => n > 1).map(([k]) => k));
  const values = globalRows.map(([k, v]) => [k, v]);
  const invalid = rows.map(([, v, draft]) => parseCodes(draft ?? formatCodes(v)) === null);
  const hasInvalid = invalid.includes(true);
  const save = useMutation({
    mutationFn: () => api.putExportSettings({ dots_only: rows[scopedIndex]?.[1], strip_trailing_dots: dots, collapse_spaces: spaces, replacements: Object.fromEntries(values.filter(([k]) => k !== "")) }),
    onSuccess: () => {
      toast(t("common.settingsSaved"));
      void qc.invalidateQueries({ queryKey: ["export-settings"] });
      void qc.invalidateQueries({ queryKey: ["template-preview"] });
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  useFormGuard({
    id: "sanitize",
    label: t("exportSettings.nameSanitisation"),
    dirty: !!q.data && (dots !== q.data.strip_trailing_dots || spaces !== q.data.collapse_spaces ||
      hasInvalid || JSON.stringify(rows.map(([k, v]) => [k, v])) !== JSON.stringify(orderRows(q.data.replacements, q.data.dots_only))),
    saving: save.isPending,
    valid: duplicates.size === 0 && !hasInvalid,
    save: () => save.mutateAsync(),
    discard: () => q.data && reset(q.data),
  });
  if (!q.data) return <QueryState of={[q]} />;
  const setRow = (i: number, v: ReplacementRow) => setRows(rows.map((r, j) => (j === i ? v : r)));
  return (
    <div className="space-y-4">
      <div className="card space-y-3 p-4">
        <h3 className="text-lg font-semibold">{t("exportSettings.nameSanitisation")}</h3>
        <div className="space-y-3 rounded-control border border-zinc-200 p-3 text-sm dark:border-zinc-700">
          <label className="flex flex-wrap items-center gap-2">
            <input type="checkbox" checked={dots} onChange={(e) => setDots(e.target.checked)} />
            {t("exportSettings.stripDots")}
            <code className="text-xs">{t("exportSettings.dotExample")}{dots ? "" : "."}</code>
          </label>
          {!dots && <Alert tone="warn">{t("exportSettings.dotsWarning")}</Alert>}
          <label className="flex flex-wrap items-center gap-2">
            <input type="checkbox" checked={spaces} onChange={(e) => setSpaces(e.target.checked)} />
            {t("exportSettings.collapseSpaces")}
            <code className="whitespace-pre-wrap text-xs">{t("exportSettings.spacesExample")} → {spaces ? t("exportSettings.spacesExample").replace(/ +/g, " ") : t("exportSettings.spacesExample")}</code>
          </label>
          <p className="text-zinc-600 dark:text-zinc-400">{t("exportSettings.fixedRules")}</p>
        </div>
        <p className="text-sm text-zinc-500 dark:text-zinc-400">
          {t("exportSettings.replacementsAppliedTo")} {t("exportSettings.unicodeHint")}
        </p>
        <div className="overflow-x-auto">
          <table className="text-sm">
            <thead>
              <tr className="text-left text-xs text-zinc-500 dark:text-zinc-400">
                <th className="pr-3">{t("exportSettings.character")}</th>
                <th className="pr-3">{t("exportSettings.replacedWith")}</th>
                <th className="pr-3">{t("exportSettings.unicode")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {rows.map(([k, v, draft], i) => {
                const fixed = i < MANDATORY_CHARS.length;
                const scoped = i === scopedIndex;
                const overridden = scoped && seen.has(".");
                const dup = !scoped && duplicates.has(k);
                return (
                  <tr key={i} data-testid={scoped ? "sanitize-row-dots" : fixed ? "sanitize-row-fixed" : "sanitize-row"}>
                    <td className="pr-3">
                      {scoped ? <span className="inline-block w-16 text-center font-mono">.</span> : fixed ? (
                        <span className="inline-flex w-16 items-center justify-center gap-1 font-mono" title={t("exportSettings.alwaysReplaced")}>
                          {k}
                          <Lock size={12} aria-label={t("exportSettings.alwaysReplaced")} className="text-zinc-400" />
                        </span>
                      ) : (
                        <input className={`input w-16 text-center font-mono ${dup ? "border-red-500" : ""}`} maxLength={1} value={k} aria-label={t("exportSettings.character")} aria-invalid={dup || undefined} onChange={(e) => setRow(i, [e.target.value, v, draft])} />
                      )}
                    </td>
                    <td className="pr-3">
                      <input className="input w-24 font-mono sm:w-40" disabled={overridden} value={v} aria-invalid={invalid[i] || undefined} aria-label={t("exportSettings.replacementOf", { k })} onChange={(e) => setRow(i, [k, e.target.value])} />
                    </td>
                    <td className="pr-3">
                      <input
                        className={`input w-32 font-mono sm:w-60 ${invalid[i] ? "border-red-500" : ""}`}
                        spellCheck={false}
                        disabled={overridden}
                        value={draft ?? formatCodes(v)}
                        aria-label={t("exportSettings.unicodeFor", { k })}
                        aria-invalid={invalid[i] || undefined}
                        onChange={(e) => {
                          const codes = e.target.value;
                          setRow(i, [k, parseCodes(codes) ?? v, codes]);
                        }}
                        onBlur={() => { if (!invalid[i]) setRow(i, [k, v]); }}
                      />
                    </td>
                    <td>
                      {scoped && (
                        <span className="text-xs" title={t("exportSettings.dotsHint")}>
                          {t(overridden ? "exportSettings.dotsOverride" : "exportSettings.dotsOnly")}
                        </span>
                      )}
                      {!fixed && !scoped && (
                        <Button size="sm" variant="ghost" iconOnly icon={X} className="btn-remove" onClick={() => setRows(rows.filter((_, j) => j !== i))} label={t("exportSettings.removeReplacementOf", { k: k || t("exportSettings.characterWord") })} />
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {hasInvalid && <Alert tone="error">{t("exportSettings.invalidCodes")}</Alert>}
        <p className="flex items-center gap-1 text-xs text-zinc-500 dark:text-zinc-400">
          <Lock size={12} aria-hidden /> {t("exportSettings.alwaysReplacedHint")}
        </p>
        {duplicates.size > 0 && (
          <Alert tone="error" data-testid="sanitize-duplicates">
            {t("exportSettings.duplicateChars", { list: [...duplicates].join(" ") })}
          </Alert>
        )}
        <div className="flex gap-2">
          <Button icon={Plus} onClick={() => setRows([...rows, ["", ""]])}>
            {t("exportSettings.character")}
          </Button>
          <ResetButton onClick={() => { setRows(orderRows(q.data.default_replacements, "．")); setDots(true); setSpaces(true); }} />
        </div>
      </div>
    </div>
  );
}

/** A dismissible suggestion to use separate folders when the phone and MP3 destinations share a path. */
function PhoneFolderNotice() {
  const t = useT();
  const profiles = useQuery({ queryKey: ["export-profiles"], queryFn: api.exportProfiles });
  const [dismissed, setDismissed] = usePersistentState<boolean>("flacflow.phoneFolderNotice", false);
  if (dismissed) return null;
  const shared = (profiles.data ?? []).find((p) => p.opus.enabled && p.opus.base_path !== "" && comparablePath(p.opus.base_path) === comparablePath(p.mp3.base_path));
  if (!shared) return null;
  const suggestion = siblingPath(shared.mp3.base_path, "phone");
  return (
    <Alert tone="info" data-testid="phone-folder-notice">
      <div className="flex flex-wrap items-center gap-2">
        <span className="min-w-0 flex-1">{t("exportSettings.phoneSharesMp3", { name: shared.name, path: suggestion })}</span>
        <Button size="sm" onClick={() => setDismissed(true)} data-testid="phone-folder-notice-dismiss">
          {t("common.close")}
        </Button>
      </div>
    </Alert>
  );
}

/** Export › Profili di export (DESIGN 18.14). */
export function ExportProfilesSection() {
  const t = useT();
  return (
    <SectionShell
      testId="section-profiles" scope="shared"
      title={t("settingsNav.profiles")}
      intro={t("settingsSec.profilesIntro")}
      effect={t.rich("settingsSec.profilesEffect", { link: <Link to="/export" className="link">{t("settingsSec.profilesEffectLink")}</Link> })}
    >
      <PhoneFolderNotice />
      <ExportProfiles />
    </SectionShell>
  );
}

/** Export › Profili encoder MP3. */
export function EncoderProfilesSection() {
  const t = useT();
  return (
    <SectionShell
      testId="section-encoders"
      title={t("settingsNav.encoders")}
      intro={t("settingsSec.encodersIntro")}
      effect={t.rich("settingsSec.encodersEffect", { link: <SettingsLink group="export" section="profiles">{t("settingsNav.profiles")}</SettingsLink> })}
    >
      <div className="@container">
        <EncoderProfiles />
      </div>
    </SectionShell>
  );
}

/** Export › Nomi dei file: sanitisation of names and the international titles format. */
export function FileNamesSection() {
  const t = useT();
  return (
    <SectionShell
      testId="section-names"
      title={t("settingsNav.names")}
      intro={t("settingsSec.namesIntro")}
      effect={t.rich("settingsSec.namesEffect", { link: <Link to="/export" className="link">{t("common.export")}</Link> })}
    >
      <SanitisationCard />
      <IntlFormatCard />
    </SectionShell>
  );
}
