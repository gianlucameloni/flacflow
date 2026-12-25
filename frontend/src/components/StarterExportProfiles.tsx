import { useMutation } from "@tanstack/react-query";
import { Folder, Plus } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import { AAC_DEFAULT_BITRATE, type EncoderProfile, type ExportProfile, type ExportSettings } from "../api/types";
import { useLeave } from "../hooks/useUnsaved";
import { useT } from "../i18n";
import { ExportFolderPicker } from "./ExportFolderPicker";
import { YEAR_ALBUM_EXAMPLE, YEAR_ALBUM_TEMPLATE } from "./NamingPresets";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Field } from "./ui/Field";

const STARTERS = {
  home: { title: "starterProfiles.home", dest: "flac", ext: "flac", format: "FLAC", coverPx: null },
  portable: { title: "starterProfiles.portable", dest: "opus", ext: "m4a", format: "AAC", coverPx: 600 },
  car: { title: "starterProfiles.car", dest: "mp3", ext: "mp3", format: "MP3", coverPx: 500 },
} as const;

type Starter = keyof typeof STARTERS;
type Props = {
  profiles: ExportProfile[];
  encoders: EncoderProfile[];
  settings: ExportSettings;
  onCreated: (profile: ExportProfile) => void;
};

export function StarterExportProfiles(props: Props) {
  const t = useT();
  const leave = useLeave();
  const [open, setOpen] = useState(false);
  return (
    <div>
      <Button icon={Plus} onClick={() => leave(() => setOpen(true))}>{t("starterProfiles.title")}</Button>
      {open && <StarterDialog {...props} onClose={() => setOpen(false)} />}
    </div>
  );
}

function StarterDialog({ profiles, encoders, settings, onCreated, onClose }: Props & { onClose: () => void }) {
  const t = useT();
  const names = new Set(profiles.map((profile) => profile.name.toLowerCase()));
  const suggestName = (id: Starter) => {
    const base = t(STARTERS[id].title);
    let name = base;
    for (let suffix = 2; names.has(name.toLowerCase()); suffix++) name = `${base} (${suffix})`;
    return name;
  };
  const [id, setId] = useState<Starter>("home");
  const [name, setName] = useState(() => suggestName("home"));
  const [folder, setFolder] = useState(settings.default_bases.flac);
  const [encoderId, setEncoderId] = useState(() => encoders.find((e) => e.mode === "cbr")?.id ?? encoders[0]?.id);
  const [picking, setPicking] = useState(false);
  const starter = STARTERS[id];
  const encoder = encoders.find((e) => e.id === encoderId);
  const duplicate = names.has(name.trim().toLowerCase());
  const base = folder.trim();
  const ext = starter.ext;
  const create = useMutation({
    meta: { inline: true },
    mutationFn: () => {
      const output = { enabled: true, base_path: base, template: YEAR_ALBUM_TEMPLATE };
      return api.createExportProfile({
        name: name.trim(),
        flac: id === "home" ? output : { enabled: false },
        mp3: id === "car"
          ? { ...output, encoder_profile_id: encoderId, cover_mode: "max", cover_max_px: STARTERS.car.coverPx }
          : { enabled: false },
        opus: id === "portable"
          ? { ...output, codec: "aac", mode: "cbr", bitrate: AAC_DEFAULT_BITRATE, cover_mode: "max", cover_max_px: STARTERS.portable.coverPx }
          : { enabled: false },
        flac_lite: { enabled: false },
      });
    },
    onSuccess: (profile) => {
      onCreated(profile);
      onClose();
    },
  });
  const canCreate = !!name.trim() && !duplicate && base.startsWith("/") && (id !== "car" || !!encoder);
  const encoderDetails = encoder && (encoder.mode === "vbr"
    ? t("starterProfiles.vbr", { quality: encoder.vbr_quality, version: encoder.id3_version })
    : t("starterProfiles.bitrate", { mode: encoder.mode.toUpperCase(), bitrate: encoder.bitrate, version: encoder.id3_version }));
  return (
    <Dialog
      enterPrimary
      open
      onClose={onClose}
      title={t("starterProfiles.title")}
      busy={create.isPending}
      testId="starter-profile-dialog"
      footer={
        <>
          <Button disabled={create.isPending} onClick={onClose}>{t("common.cancel")}</Button>
          <Button variant="primary" disabled={!canCreate || create.isPending} onClick={() => create.mutate()}>{t("starterProfiles.create")}</Button>
        </>
      }
    >
      <Field label={t("starterProfiles.choose")}>
        <select className="input" value={id} disabled={create.isPending} onChange={(e) => {
          const next = e.target.value as Starter;
          setId(next);
          setName(suggestName(next));
          setFolder(settings.default_bases[STARTERS[next].dest]);
          create.reset();
        }}>
          {(Object.keys(STARTERS) as Starter[]).map((key) => <option key={key} value={key}>{t(STARTERS[key].title)}</option>)}
        </select>
      </Field>
      <Field label={t("exportSettings.profileName")} error={duplicate ? t("starterProfiles.nameUsed") : undefined}>
        <input className="input" value={name} maxLength={80} disabled={create.isPending} onChange={(e) => setName(e.target.value)} />
      </Field>
      <div className="flex items-end gap-2">
        <Field label={t("exportSettings.baseFolder")} className="min-w-0 flex-1">
          <input className="input font-mono" value={folder} spellCheck={false} disabled={create.isPending} onChange={(e) => setFolder(e.target.value)} />
        </Field>
        <Button icon={Folder} disabled={create.isPending} onClick={() => setPicking(true)}>{t("common.browse")}</Button>
      </div>
      {!base.startsWith("/") && <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("exportSettings.anAbsolutePath")}</p>}
      {id === "car" && (
        <Field label={t("exportSettings.encoderProfile")}>
          <select className="input" value={encoderId ?? ""} disabled={create.isPending} onChange={(e) => setEncoderId(Number(e.target.value))}>
            {encoders.map((e) => <option key={e.id} value={e.id}>{e.name}</option>)}
          </select>
        </Field>
      )}
      <div className="space-y-1 rounded-control bg-zinc-50 p-3 text-sm dark:bg-zinc-800" data-testid="starter-profile-preview">
        <p className="font-medium">{starter.format}{id === "portable" && ` · ${t("starterProfiles.bitrateOnly", { n: AAC_DEFAULT_BITRATE })}`}{id === "car" && encoderDetails && ` · ${encoderDetails}`}</p>
        <p>{starter.coverPx ? t("starterProfiles.coverMax", { n: starter.coverPx }) : t("starterProfiles.coverOriginal")}</p>
        <code className="block break-all text-xs">{base && `${base.replace(/\/+$/, "")}/`}{YEAR_ALBUM_EXAMPLE}.{ext}</code>
      </div>
      <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("starterProfiles.playerHelp")}</p>
      {create.error && <Alert tone="error">{create.error.message}</Alert>}
      <ExportFolderPicker open={picking} initial={base} title={t("exportSettings.baseFolder")} onCancel={() => setPicking(false)} onPick={(path) => {
        setFolder(path);
        setPicking(false);
      }} />
    </Dialog>
  );
}
