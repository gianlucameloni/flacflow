import type { DestinationConfig, UsbTarget } from "../api/types";
import { useT } from "../i18n";
import { Field } from "./ui/Field";

type Props = {
  ext: string;
  value: DestinationConfig;
  onChange: (patch: Partial<DestinationConfig>) => void;
};

const defaults: UsbTarget = { max_px: 800, max_kib: 250, path_bytes: 240, depth: 8 };
const ranges = {
  max_px: [100, 4096], max_kib: [8, 4096], path_bytes: [32, 4096], depth: [1, 64],
  folder_px: [100, 10000], quality: [1, 100],
} as const;
type Range = keyof typeof ranges;

function within(value: number, range: Range) {
  const [min, max] = ranges[range];
  return Number.isInteger(value) && value >= min && value <= max;
}

export function folderValid(folder: DestinationConfig["folder_cover"]) {
  return !folder || (within(folder.max_px, "folder_px") && within(folder.jpeg_quality, "quality"));
}

export function targetValid({ usb, folder_cover, jpeg_quality }: DestinationConfig) {
  return (!usb || (Object.keys(defaults) as (keyof UsbTarget)[]).every(k => within(usb[k], k)))
    && within(jpeg_quality, "quality")
    && folderValid(folder_cover);
}

function Limit({ label, range, value, change, testId }: {
  label: string; range: Range; value: number; change: (n: number) => void; testId: string;
}) {
  const [min, max] = ranges[range];
  return (
    <Field label={label} error={within(value, range) ? undefined : `${min} – ${max}`}>
      <input type="number" min={min} max={max} step={1} className="input w-full" data-testid={testId}
        value={value || ""} onChange={(e) => change(Number(e.currentTarget.value))} />
    </Field>
  );
}

export function TargetSettings({ value, onChange, ext }: Props) {
  const t = useT();
  const usb = value.usb;
  const limit = (k: keyof UsbTarget, label: string) => usb && (
    <Limit label={label} range={k} value={usb[k]} testId={`usb-${k}-${ext}`}
      change={(n) => onChange({ usb: { ...usb, [k]: n } })} />
  );
  return (
    <div className={usb ? "space-y-3 rounded-panel bg-indigo-50 p-3 dark:bg-indigo-950/40" : ""}>
      <label className="flex items-center gap-2 text-sm font-medium">
        <input type="checkbox" checked={!!usb} data-testid={`usb-enable-${ext}`}
          onChange={(e) => onChange({ usb: e.target.checked ? defaults : null,
            jpeg_quality: within(value.jpeg_quality, "quality") ? value.jpeg_quality : 90 })} />
        {t("usb.target")}
      </label>
      {usb && <>
        <p className="text-xs">{t("usb.help")}</p>
        <div className="grid gap-3 sm:grid-cols-3">
          {limit("max_px", t("exportSettings.maximumSidePx"))}
          {limit("max_kib", t("usb.size"))}
          <Limit label={t("usb.quality")} range="quality" value={value.jpeg_quality}
            testId={`jpeg-quality-${ext}`} change={(n) => onChange({ jpeg_quality: n })} />
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          {limit("path_bytes", t("usb.bytes"))}
          {limit("depth", t("usb.depth"))}
        </div>
        <p className="text-xs">{t("usb.limits")}</p>
      </>}
    </div>
  );
}

export function JpegQuality({ value, onChange, ext }: Props) {
  const t = useT();
  return (
    <Field label={t("exportSettings.jpegQuality1")}>
      <input type="number" min={1} max={100} className="input" data-testid={`jpeg-quality-${ext}`}
        value={value.jpeg_quality}
        onChange={e => onChange({ jpeg_quality: Math.max(1, Math.min(100, Number(e.target.value) || 90)) })} />
    </Field>
  );
}

export function FolderArtwork({ value, onChange, ext }: Props) {
  const t = useT();
  const folder = value.folder_cover;
  return (
    <div data-testid={`folder-artwork-${ext}`} className="ml-5 space-y-2 border-l border-zinc-300 pl-3 dark:border-zinc-700">
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={!!folder} data-testid={`folder-cover-${ext}`}
          onChange={(e) => onChange({ folder_cover: e.target.checked
            ? { mode: "source", max_px: 2000, jpeg_quality: 95 } : null })} />
        {t("usb.folder")}
      </label>
      {!value.usb && !folder && value.cover_mode === "source" && (
        <div className="grid items-end gap-2 sm:grid-cols-3">
          <JpegQuality value={value} onChange={onChange} ext={ext} />
          <p className="text-xs text-zinc-500 sm:col-span-2 dark:text-zinc-400">{t("exportSettings.folderConversion")}</p>
        </div>
      )}
      {value.usb && !folder && <p className="text-xs">{t("usb.independent")}</p>}
      {folder && <>
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="cover.jpg">
            <select className="input w-full" value={folder.mode} data-testid={`folder-mode-${ext}`}
              onChange={(e) => onChange({ folder_cover: { ...folder, mode: e.target.value as "max" | "source",
                max_px: within(folder.max_px, "folder_px") ? folder.max_px : 2000 } })}>
              <option value="source">{t("usb.source")}</option>
              <option value="max">{t("exportSettings.maximumSize")}</option>
            </select>
          </Field>
          {folder.mode === "max" && <Limit label={t("exportSettings.maximumSidePx")} range="folder_px" value={folder.max_px}
            testId={`folder-px-${ext}`} change={(max_px) => onChange({ folder_cover: { ...folder, max_px } })} />}
          <Limit label={t("exportSettings.jpegQuality1")} range="quality" value={folder.jpeg_quality}
            testId={`folder-quality-${ext}`} change={(jpeg_quality) => onChange({ folder_cover: { ...folder, jpeg_quality } })} />
        </div>
        <p className="text-xs">{t("usb.folderHelp")}</p>
      </>}
    </div>
  );
}
