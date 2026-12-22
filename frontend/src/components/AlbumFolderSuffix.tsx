import { useState } from "react";
import type { AlbumSummary } from "../api/types";
import { useT } from "../i18n";
import { albumTitle } from "../lib";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Field } from "./ui/Field";

// i18n-ignore: path template with units that stay the same across languages.
const RESOLUTION_SUFFIX = "[{bitdepth} bit {samplerate} Hz]";

export function AlbumFolderSuffix({ album, suffix, onApply, onClose }: {
  album: AlbumSummary;
  suffix: string;
  onApply: (value: string) => void;
  onClose: () => void;
}) {
  const t = useT();
  const [value, setValue] = useState(suffix);
  return (
    <Dialog
      enterPrimary
      open
      title={t("export.editionTitle", { album: albumTitle(album) })}
      subtitle={album.folder_rel}
      onClose={onClose}
      testId="album-folder-suffix"
      footer={<>
        <Button onClick={onClose}>{t("common.cancel")}</Button>
        <Button variant="primary" onClick={() => onApply(value.trim())}>{t("common.apply")}</Button>
      </>}
    >
      <div className="space-y-3">
        <div className="flex flex-wrap gap-2">
          <Button size="sm" onClick={() => setValue("")}>{t("export.editionProfileName")}</Button>
          <Button size="sm" disabled={!album.provider_name} onClick={() => setValue("[{provider}]")}>
            {t("export.editionProvider")}
          </Button>
          <Button size="sm" disabled={album.source_kind !== "lossless"} onClick={() => setValue(RESOLUTION_SUFFIX)}>
            {t("export.editionResolution")}
          </Button>
        </div>
        <Field label={t("export.editionSuffix")} hint={t("export.editionHint")}>
          <input className="input w-full" value={value} maxLength={500} onChange={(e) => setValue(e.target.value)} />
        </Field>
      </div>
    </Dialog>
  );
}
