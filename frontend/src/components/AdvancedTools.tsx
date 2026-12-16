import { useNavigate } from "@tanstack/react-router";
import { ArrowLeft, ChevronRight, CircleHelp, FolderInput, ListChecks, Mic2, ScanLine, SlidersHorizontal, Tags, type LucideIcon } from "lucide-react";
import { type ReactNode, useState } from "react";
import type { AlbumSummary } from "../api/types";
import { useT } from "../i18n";
import { type BulkSpec } from "./BulkDialog";
import { type Anchor, MenuHeading, MenuItem, MenuSep, Popover } from "./Popover";
import { ProviderPicker, ruleProviderOf } from "./ProviderPicker";

type Section = "tags" | "rules" | "check" | "structure" | "direct" | "help";
type Props = {
  anchor: Anchor;
  quick: boolean;
  close: () => void;
  album?: AlbumSummary;
  albumId: number | null;
  albumScope: string;
  tagsScope: string;
  rulesScope: string;
  controlsScope: string;
  canTransform: boolean;
  run?: () => void;
  bulk: (spec: BulkSpec) => void;
  check: () => void;
  analyze: () => void;
  report?: () => void;
  spectrum?: () => void;
  move?: () => void;
  group?: () => void;
  merge: () => void;
  lyrics: () => void;
  preferences: ReactNode;
  manual: ReactNode;
};

/** A single popover with a back button. Remount per section to remeasure near the viewport edge
 * and move focus into the new list, without closing on pointer movement. */
export function AdvancedTools(props: Props) {
  const t = useT();
  const navigate = useNavigate();
  const [section, setSection] = useState<Section | null>(props.quick ? "tags" : null);
  const { close, album, albumId } = props;
  const provider = album && ruleProviderOf(album);
  const profileName = album?.provider_name ?? (album?.suggested_provider_name
    ? t("rules.suggestedName", { name: album.suggested_provider_name }) : null);
  const labels = {
    tags: t("workspace.tagTools"),
    rules: [t("workspace.rulesLabel"), profileName].filter(Boolean).join(" · "),
    check: t("advanced.check"),
    structure: t("advanced.structure"),
    direct: t("advanced.direct"),
    help: t("advanced.help"),
  };
  const entry = (key: Section, Icon: LucideIcon, hint?: string) => (
    <MenuItem data-testid={`advanced-${key}`} onClick={() => setSection(key)}>
      <Icon aria-hidden size={16} className="shrink-0" />
      <span>{labels[key]}{hint && <small className="block text-zinc-500 dark:text-zinc-400">{hint}</small>}</span>
      <ChevronRight size={14} className="ml-auto shrink-0" aria-hidden />
    </MenuItem>
  );
  const action = (label: string, run?: () => void, id?: string) => (
    <MenuItem data-testid={id} disabled={!run} onClick={() => { close(); run?.(); }}>{label}</MenuItem>
  );
  const back = () => section && !props.quick ? setSection(null) : close();
  return (
    <Popover key={section ?? "main"} anchor={props.anchor} onClose={close} className="w-80 py-1" label={section ? labels[section] : t("workspace.more")}>
      <div onKeyDown={e => {
        if (e.target instanceof HTMLSelectElement) { e.stopPropagation(); return; }
        if (e.key === "ArrowLeft") { e.preventDefault(); back(); }
      }}>
        {section && <>
          <MenuItem data-testid="advanced-back" onClick={back}>
            <ArrowLeft size={15} aria-hidden /> {t("norm.back")} · {labels[section]}
          </MenuItem>
          <MenuSep />
        </>}
        {!section && <>
          <MenuHeading>{t("advanced.confirmed")}</MenuHeading>
          {entry("tags", Tags, props.tagsScope)}
          {entry("rules", SlidersHorizontal, props.rulesScope)}
          {entry("check", ScanLine, props.controlsScope)}
          {entry("structure", FolderInput)}
          <MenuItem onClick={() => { close(); props.lyrics(); }}>
            <Mic2 size={16} aria-hidden />
            <span>{t("lyrics.menu")}<small className="block text-zinc-500 dark:text-zinc-400">{props.controlsScope}</small></span>
          </MenuItem>
          {albumId !== null && <><MenuSep />{entry("direct", ListChecks, props.albumScope)}</>}
          <MenuSep />
          {entry("help", CircleHelp)}
        </>}
        {section === "tags" && <>
          <MenuHeading>{props.tagsScope}</MenuHeading>
          {([
            ["find_replace", "workspace.findAndReplace"],
            ["set_value", "workspace.setValue"],
            ["case", "workspace.changeCase"],
            ["from_filename", "workspace.tagsFromFile"],
            ["renumber", "workspace.renumberTracks"],
            ["totals", "workspace.computeTotals"],
          ] as const).map(([kind, key]) => (
            <MenuItem key={kind} disabled={!props.canTransform} onClick={() => { close(); props.bulk({ action: kind }); }}>{t(key)}</MenuItem>
          ))}
        </>}
        {section === "rules" && <>
          <MenuHeading>{props.rulesScope}</MenuHeading>
          {album?.normalization_status && <p className="px-3 py-1 text-xs">{t("guide.savedOnly")}</p>}
          {action(t("advanced.preview"), props.run, "advanced-run")}
          <MenuSep />
          {album && <>
            <MenuHeading>{props.albumScope}</MenuHeading>
            <div className="space-y-1 px-3 py-2">
              <p>{t("advanced.changeProfile")}</p>
              <ProviderPicker album={album} hideEdit />
            </div>
          </>}
          {action(t("advanced.configure"), () => void navigate({
            to: "/settings", search: { tab: "albums", section: "rules", provider: provider == null ? undefined : String(provider) },
          }), "provider-rules-link")}
        </>}
        {section === "check" && <>
          {props.report && <><MenuHeading>{props.albumScope}</MenuHeading>
            {action(t("qualityReport.title"), props.report)}
            <MenuSep /></>}
          <MenuHeading>{props.controlsScope}</MenuHeading>
          {action(t("common.startIntegrityCheck"), props.check)}
          {action(t("common.startAnalysis"), props.analyze)}
          <p className="px-3 py-1 text-xs text-zinc-500 dark:text-zinc-400">{t("workspace.readOnlyThe")}</p>
          <MenuSep />
          <MenuHeading>{t("advanced.oneTrack")}</MenuHeading>
          {action(t("workspace.spectrogram2"), props.spectrum)}
        </>}
        {section === "structure" && <>
          <MenuHeading>{props.move ? props.controlsScope : t("advanced.selection")}</MenuHeading>
          {action(t("workspace.moveTracks"), props.move)}
          <MenuSep />
          <MenuHeading>{t("common.album")}</MenuHeading>
          {action(t("workspace.mergeAlbums2"), props.merge, "merge-albums")}
          {props.group && action(t("albumGrouping.menu"), props.group)}
        </>}
        {section === "direct" && albumId !== null && <>
          <MenuHeading>{t("advanced.draft")} · {props.albumScope}</MenuHeading>
          {([
            ["identity", "metadata.identity"], ["artists", "norm.artists"], ["fields", "norm.album"],
            ["names", "norm.tracks"], ["art", "metadata.art"], ["summary", "norm.summary"],
          ] as const).map(([field, key], index) => (
            <MenuItem key={field} data-testid={`advanced-step-${field}`} onClick={() => {
              close();
              void navigate({ to: "/album/$albumId", params: { albumId: String(albumId) }, search: { review: "normalize", field } });
            }}>{index + 1} · {t(key)}</MenuItem>
          ))}
          <MenuSep />
          <MenuHeading>{t("advanced.standalone")}</MenuHeading>
          {props.manual}
        </>}
        {section === "help" && props.preferences}
      </div>
    </Popover>
  );
}
