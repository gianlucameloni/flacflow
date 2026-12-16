import { ArrowLeft, ChevronRight, CircleHelp, FolderInput, Mic2, ScanLine, Tags, type LucideIcon } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useT } from "../i18n";
import { type BulkSpec } from "./BulkDialog";
import { type Anchor, MenuHeading, MenuItem, MenuSep, Popover } from "./Popover";

type Section = "tags" | "check" | "structure" | "help";
type Props = {
  anchor: Anchor;
  quick: boolean;
  close: () => void;
  albumId: number | null;
  albumScope: string;
  tagsScope: string;
  controlsScope: string;
  canTransform: boolean;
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
  const [section, setSection] = useState<Section | null>(props.quick ? "tags" : null);
  const { close, albumId } = props;
  const labels = {
    tags: t("workspace.tagTools"),
    check: t("advanced.check"),
    structure: t("advanced.structure"),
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
          {entry("check", ScanLine, props.controlsScope)}
          {entry("structure", FolderInput)}
          <MenuItem onClick={() => { close(); props.lyrics(); }}>
            <Mic2 size={16} aria-hidden />
            <span>{t("lyrics.menu")}<small className="block text-zinc-500 dark:text-zinc-400">{props.controlsScope}</small></span>
          </MenuItem>
          {albumId !== null && <>
            <MenuSep />
            <MenuHeading>{t("advanced.standalone")}</MenuHeading>
            <p className="px-3 py-1 text-xs text-zinc-600 dark:text-zinc-400">{props.albumScope}</p>
            {props.manual}
          </>}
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
        {section === "help" && props.preferences}
      </div>
    </Popover>
  );
}
