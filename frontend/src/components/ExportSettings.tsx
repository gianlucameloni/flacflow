import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Folder, Plus, Trash2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import { AAC_DEFAULT_BITRATE, EXTRA_EXTENSIONS, type ExtraExtension, OPUS_DEFAULT_BITRATE } from "../api/types";
import type { DestinationConfig, EncoderProfile, ExportProfile, FlacConfig, FlacLiteConfig, ExportProfileInput, ExportSettings as Settings, Mp3Config, OpusConfig } from "../api/types";
import { ConfirmDialog } from "./ConfirmDialog";
import { ExportFolderPicker } from "./ExportFolderPicker";
import { TemplatePreviewList } from "./TemplatePreviewList";
import { toast } from "./Toast";
import { Button } from "./ui/Button";
import { Field } from "./ui/Field";
import { EmptyState } from "./ui/EmptyState";
import { Spinner } from "./ui/Spinner";
import { useFormGuard, useLeave } from "../hooks/useUnsaved";
import { TabPanel, Tabs } from "./ui/Tabs";


const HELP = (
  <p className="text-xs text-zinc-500 dark:text-zinc-400">
    Variabili: <code>{"{album}"}</code>, <code>{"{track:02}"}</code>, <code>{"{albumartist|artist}"}</code>, condizionali{" "}
    <code>{"{year?[{year}] }"}</code> / <code>{"{!multidisc?…}"}</code>; derivate: year, disc, disctotal, track, tracktotal, multidisc,
    provider, samplerate, bitdepth. L'estensione è aggiunta automaticamente.
  </p>
);

function errMsg(e: unknown) {
  return e instanceof Error ? e.message : String(e);
}

// ------------------------------------------------------------------ export profiles

function DestinationEditor<T extends DestinationConfig>({
  title,
  ext,
  value,
  onChange,
  presets,
  roots,
  extra,
}: {
  title: string;
  ext: "flac" | "mp3" | "opus" | "m4a" | "flac_lite";
  value: T;
  onChange: (v: T) => void;
  presets: number[];
  roots: string[];
  extra?: React.ReactNode;
}) {
  const set = (patch: Partial<DestinationConfig>) => onChange({ ...value, ...patch });
  const [picking, setPicking] = useState(false);
  const base = value.base_path.replace(/\/+$/, "");
  const inRoot = roots.some((r) => base === r.replace(/\/+$/, "") || base.startsWith(r.replace(/\/+$/, "") + "/"));
  const baseError = !base.startsWith("/") ? "Serve un percorso assoluto" : !inRoot ? "Fuori dalle radici consentite" : null;
  return (
    <fieldset className="card space-y-3 p-4" data-testid={`dest-${ext}`}>
      <legend className="px-1 text-sm font-semibold">{title}</legend>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={value.enabled} onChange={(e) => set({ enabled: e.target.checked })} />
        Attiva di default all'export
      </label>
      <Field label="Cartella base">
        <div className="flex gap-2">
          <input
            className={`input font-mono`}
            data-testid={`base-path-${ext}`}
            spellCheck={false}
            value={value.base_path}
            onChange={(e) => set({ base_path: e.target.value })}
            aria-label={`Cartella base ${title}`}
          />
          <Button className="whitespace-nowrap" icon={Folder} data-testid={`pick-base-${ext}`} onClick={() => setPicking(true)}>
            Sfoglia…
          </Button>
        </div>
        {baseError && (
          <span className="mt-1 block text-xs text-red-700 dark:text-red-400" data-testid={`base-error-${ext}`}>
            {baseError}
          </span>
        )}
      </Field>
      <ExportFolderPicker
        open={picking}
        initial={base}
        title={`Cartella base ${title}`}
        onCancel={() => setPicking(false)}
        onPick={(p) => {
          set({ base_path: p });
          setPicking(false);
        }}
      />
      <Field label="Template del percorso">
        <textarea
          className={`input font-mono`}
          rows={2}
          spellCheck={false}
          value={value.template}
          onChange={(e) => set({ template: e.target.value })}
          aria-label={`Template ${title}`}
        />
      </Field>
      {HELP}
      <TemplatePreviewList template={value.template} ext={ext} prefix={base} />
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Copertina">
          <select className="input" value={value.cover_mode} onChange={(e) => set({ cover_mode: e.target.value as "source" | "max" })}>
            <option value="source">Come sorgente</option>
            <option value="max">Dimensione massima</option>
          </select>
        </Field>
        <Field label="Lato massimo (px)">
          <select className="input" disabled={value.cover_mode !== "max"} value={value.cover_max_px} onChange={(e) => set({ cover_max_px: Number(e.target.value) })}>
            {[...new Set([...presets, value.cover_max_px])].sort((a, b) => a - b).map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Qualità JPEG (1-100)">
          <input
            type="number"
            min={1}
            max={100}
            className="input"
            value={value.jpeg_quality}
            onChange={(e) => set({ jpeg_quality: Math.max(1, Math.min(100, Number(e.target.value) || 90)) })}
          />
        </Field>
      </div>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={value.cover_jpg} onChange={(e) => set({ cover_jpg: e.target.checked })} />
        Scrivi anche <code>cover.jpg</code> nella cartella dell'album
      </label>
      <Field label="ReplayGain">
        <select
          className="input"
          data-testid="replaygain-select"
          value={value.replaygain ?? "off"}
          onChange={(e) => set({ replaygain: e.target.value as "off" | "track" | "album" })}
        >
          <option value="off">Disattivato</option>
          <option value="track">Traccia</option>
          <option value="album">Traccia + album</option>
        </select>
      </Field>
      {(value.replaygain ?? "off") !== "off" && (
        <p className="text-xs text-zinc-500 dark:text-zinc-400" data-testid="replaygain-help">
          ReplayGain 2.0 (EBU R128, riferimento −18 LUFS), calcolato sulla sorgente FLAC. Vengono scritti solo i tag: l'audio non viene modificato.
          {value.replaygain === "album" && " L'album è quello del workspace, con tutte le sue tracce (anche quelle non selezionate per l'export)."}{" "}
          I tag ReplayGain presenti nell'overlay vengono sostituiti da quelli calcolati{value.replaygain === "track" ? " (anche quelli d'album, per non lasciare valori incoerenti)" : ""}.
        </p>
      )}
      <label className="flex items-center gap-2 text-sm" title="Rilegge ogni file scritto: flac -t / decodifica completa, MD5 o durata, tag e immagini">
        <input type="checkbox" data-testid="verify-toggle" checked={value.verify} onChange={(e) => set({ verify: e.target.checked })} />
        Verifica ogni file dopo la scrittura
      </label>
      <label className="flex items-center gap-2 text-sm" title="Un file .m3u8 per album con le tracce in ordine disco/traccia, scritto dopo la verifica dei file dell'album">
        <input type="checkbox" data-testid={`playlist-toggle-${ext}`} checked={value.playlist ?? false} onChange={(e) => set({ playlist: e.target.checked })} />
        Scrivi una playlist <code>.m3u8</code> per album
      </label>
      {extra}
    </fieldset>
  );
}

/** Opus / AAC for the phone: codec and bitrate live here (no shared encoder profile). */
function OpusExtras({ value, onChange }: { value: OpusConfig; onChange: (v: OpusConfig) => void }) {
  const aac = value.codec === "aac";
  const setCodec = (codec: "opus" | "aac") =>
    onChange({
      ...value,
      codec,
      // the default of each codec follows the switch while the value is still the other one's default
      mode: codec === "opus" ? "vbr" : "cbr",
      bitrate: value.bitrate === (codec === "opus" ? AAC_DEFAULT_BITRATE : OPUS_DEFAULT_BITRATE) ? (codec === "opus" ? OPUS_DEFAULT_BITRATE : AAC_DEFAULT_BITRATE) : value.bitrate,
    });
  return (
    <div className="space-y-2" data-testid="opus-extras">
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Codec">
          <select className="input" data-testid="opus-codec" value={value.codec} onChange={(e) => setCodec(e.target.value as "opus" | "aac")}>
            <option value="opus">Opus (.opus)</option>
            <option value="aac">AAC (.m4a)</option>
          </select>
        </Field>
        <Field label="Modalità">
          <select className="input" data-testid="opus-mode" value={value.mode} onChange={(e) => onChange({ ...value, mode: e.target.value as "vbr" | "cbr" })}>
            <option value="vbr">VBR</option>
            <option value="cbr">CBR</option>
          </select>
        </Field>
        {aac && value.mode === "vbr" ? (
          <Field label="Qualità VBR (0,1-2)">
            <input type="number" step={0.1} min={0.1} max={2} className="input" value={value.aac_quality} onChange={(e) => onChange({ ...value, aac_quality: Math.max(0.1, Math.min(2, Number(e.target.value) || 1)) })} />
          </Field>
        ) : (
          <Field label="Bitrate (kbps)">
            <input type="number" min={aac ? 32 : 6} max={aac ? 512 : 510} className="input" data-testid="opus-bitrate" value={value.bitrate} onChange={(e) => onChange({ ...value, bitrate: Number(e.target.value) || (aac ? AAC_DEFAULT_BITRATE : OPUS_DEFAULT_BITRATE) })} />
          </Field>
        )}
      </div>
      <p className="text-xs text-zinc-500 dark:text-zinc-400">
        {aac
          ? "Encoder AAC nativo di ffmpeg (CBR 256 kbps di default), file .m4a con atomi MP4 e copertina «covr». ReplayGain in ----:com.apple.iTunes:replaygain_*."
          : "libopus (VBR 160 kbps di default, compression_level 10), sempre a 48 kHz. Tag come i Vorbis comment del FLAC, copertina in METADATA_BLOCK_PICTURE. Con il ReplayGain vengono scritti R128_TRACK_GAIN e R128_ALBUM_GAIN (RFC 7845, rispetto a −23 LUFS) e non i tag REPLAYGAIN_*."}{" "}
        I file extra non vengono copiati su questa destinazione.
      </p>
    </div>
  );
}

/** FLAC ridotto: the ceilings and the compression level (DESIGN 14.8). */
function FlacLiteExtras({ value, onChange }: { value: FlacLiteConfig; onChange: (v: FlacLiteConfig) => void }) {
  return (
    <div className="space-y-2" data-testid="flac-lite-extras">
      <div className="flex flex-wrap gap-x-6 gap-y-1">
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" data-testid="lite-limit-rate" checked={value.limit_rate} onChange={(e) => onChange({ ...value, limit_rate: e.target.checked })} />
          Frequenza massima 44,1 / 48 kHz
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" data-testid="lite-limit-depth" checked={value.limit_depth} onChange={(e) => onChange({ ...value, limit_depth: e.target.checked })} />
          Profondità massima 16 bit (con dither)
        </label>
      </div>
      <Field label="Livello di compressione (0-8)" className="max-w-48">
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
      <p className="text-xs text-zinc-500 dark:text-zinc-400">
        88,2 e 176,4 kHz diventano 44,1 kHz, 96 e 192 kHz diventano 48 kHz (ricampionamento soxr, come per gli MP3). I file già entro i limiti si
        scrivono come nella destinazione FLAC: metadati riscritti, audio identico. Il livello di compressione vale solo per i file
        ricodificati. Dopo la scrittura ogni file viene controllato con <code>flac -t</code>.
      </p>
    </div>
  );
}

function FlacExtras({ value, onChange }: { value: FlacConfig; onChange: (v: FlacConfig) => void }) {
  const exts = value.extra_exts ?? [];
  const toggle = (e: ExtraExtension) =>
    onChange({ ...value, extra_exts: EXTRA_EXTENSIONS.filter((x) => (x === e ? !exts.includes(e) : exts.includes(x))) });
  return (
    <div className="space-y-2" data-testid="flac-extras">
      <label className="flex items-center gap-2 text-sm" title="Booklet e altri file dell'acquisto, copiati senza rinominarli (solo il nome viene sanificato)">
        <input type="checkbox" data-testid="extra-files-toggle" checked={value.extra_files ?? true} onChange={(e) => onChange({ ...value, extra_files: e.target.checked })} />
        Copia i file extra accanto all&apos;album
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
            Vengono cercati nella cartella sorgente dell&apos;album e nelle sue sottocartelle disco (CD1/…), mantenendo il percorso relativo. Se è
            attiva <code>cover.jpg</code>, l&apos;immagine scelta come copertina della cartella non viene copiata una seconda volta.
          </p>
        </div>
      )}
      <label className="flex items-center gap-2 text-sm" title="Provider, cartella sorgente, data, versione, MD5 dell'audio e sha256 di ogni file">
        <input type="checkbox" data-testid="manifest-toggle" checked={value.manifest ?? false} onChange={(e) => onChange({ ...value, manifest: e.target.checked })} />
        Scrivi il manifest di provenienza (<code>flacflow.json</code>) nella cartella dell&apos;album
      </label>
    </div>
  );
}

function ProfileEditor({ profile, encoders, settings }: { profile: ExportProfile; encoders: EncoderProfile[]; settings: Settings }) {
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
      toast("Profilo salvato");
      inv();
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  useFormGuard({
    id: `profile:${profile.id}`,
    label: `Profilo di export «${profile.name}»`,
    dirty,
    saving: save.isPending,
    valid: !!draft.name.trim(),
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
        toast(`Modalità automatica disattivata per: ${r.auto_disabled.join(", ")} (il profilo non esiste più)`);
      }
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  const rootPaths = settings.roots.map((r) => r.path);
  return (
    <div className="space-y-4">
      <div className="card flex flex-wrap items-end gap-3 p-4">
        <Field label="Nome del profilo" className="min-w-48 flex-1">
          <input className="input" value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
        </Field>
        <Button icon={Copy} disabled={dirty} title={dirty ? "Salva prima di duplicare" : ""} onClick={() => dup.mutate()}>
          Duplica
        </Button>
        <Button variant="danger-ghost" icon={Trash2} onClick={() => setConfirmDelete(true)}>
          Elimina profilo
        </Button>
      </div>
      <div className="space-y-1 text-xs text-zinc-500 dark:text-zinc-400" data-testid="export-roots">
        <p>
          Radici di export consentite (<code>FLACFLOW_EXPORT_ROOTS</code>):{" "}
          {settings.roots.map((r, i) => (
            <span key={r.path}>
              {i > 0 && ", "}
              <code>{r.path}</code>
            </span>
          ))}
          . Le cartelle base devono stare dentro una radice e mai dentro (né contenere) sorgente, configurazione o workspace.
        </p>
        {settings.roots.filter((r) => r.error).map((r) => (
          <p key={r.path} className="flex items-center gap-1 text-red-700 dark:text-red-400">
            <X size={12} aria-hidden /> {r.path}: {r.error}
          </p>
        ))}
      </div>
      <DestinationEditor<FlacConfig>
        title="FLAC"
        ext="flac"
        value={draft.flac}
        onChange={(flac) => setDraft({ ...draft, flac })}
        presets={settings.cover_presets}
        roots={rootPaths}
        extra={<FlacExtras value={draft.flac} onChange={(flac) => setDraft({ ...draft, flac })} />}
      />
      <DestinationEditor<Mp3Config>
        title="MP3"
        ext="mp3"
        value={draft.mp3}
        onChange={(mp3) => setDraft({ ...draft, mp3 })}
        presets={settings.cover_presets}
        roots={rootPaths}
        extra={
          <Field label="Profilo encoder">
            <select
              className="input"
              value={draft.mp3.encoder_profile_id ?? ""}
              onChange={(e) => setDraft({ ...draft, mp3: { ...draft.mp3, encoder_profile_id: e.target.value ? Number(e.target.value) : null } })}
            >
              <option value="">— nessuno —</option>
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
        title={draft.opus.codec === "aac" ? "AAC (telefono)" : "Opus (telefono)"}
        ext={draft.opus.codec === "aac" ? "m4a" : "opus"}
        value={draft.opus}
        onChange={(opus) => setDraft({ ...draft, opus })}
        presets={settings.cover_presets}
        roots={rootPaths}
        extra={<OpusExtras value={draft.opus} onChange={(opus) => setDraft({ ...draft, opus })} />}
      />
      <DestinationEditor<FlacLiteConfig>
        title="FLAC ridotto"
        ext="flac_lite"
        value={draft.flac_lite}
        onChange={(flac_lite) => setDraft({ ...draft, flac_lite })}
        presets={settings.cover_presets}
        roots={rootPaths}
        extra={<FlacLiteExtras value={draft.flac_lite} onChange={(flac_lite) => setDraft({ ...draft, flac_lite })} />}
      />
      <ConfirmDialog
        open={confirmDelete}
        title={`Eliminare «${profile.name}»?`}
        message="Il profilo di export viene eliminato (i file già esportati non cambiano)."
        confirmLabel="Elimina profilo"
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
  const [name, setName] = useState("");
  const leave = useLeave();
  return (
    <aside className="card h-fit space-y-1 p-2">
      {items.map((p) => (
        <button
          key={p.id}
          className={`block w-full rounded-md px-3 py-1.5 text-left text-sm ${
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
        <Button type="submit" iconOnly icon={Plus} label="Aggiungi" disabled={!name.trim()} />
      </form>
    </aside>
  );
}

function ExportProfiles() {
  const qc = useQueryClient();
  const profiles = useQuery({ queryKey: ["export-profiles"], queryFn: api.exportProfiles });
  const encoders = useQuery({ queryKey: ["encoder-profiles"], queryFn: api.encoderProfiles });
  const settings = useQuery({ queryKey: ["export-settings"], queryFn: api.exportSettings });
  const [sel, setSel] = useState<number | null>(null);
  const list = profiles.data ?? [];
  const current = list.find((p) => p.id === sel) ?? list[0];
  const create = useMutation({
    mutationFn: (name: string) => {
      const base = current;
      return api.createExportProfile({
        name,
        flac: base?.flac ?? ({ enabled: true, base_path: settings.data?.default_bases.flac ?? "", template: "{artist}/{album}/{track:02}. {title}", cover_mode: "source", cover_max_px: 1000, jpeg_quality: 90, cover_jpg: false, replaygain: "off", verify: true, playlist: false, extra_files: true, extra_exts: [], manifest: false } as FlacConfig),
        mp3: base?.mp3 ?? ({ enabled: true, base_path: settings.data?.default_bases.mp3 ?? "", template: "{artist}/{album}/{track:02}. {title}", cover_mode: "max", cover_max_px: 1000, jpeg_quality: 90, cover_jpg: false, verify: true, playlist: false, encoder_profile_id: encoders.data?.[0]?.id ?? null } as Mp3Config),
        opus: base?.opus ?? ({ enabled: false, base_path: settings.data?.default_bases.opus ?? "", template: "{artist}/{album}/{track:02}. {title}", cover_mode: "source", cover_max_px: 1000, jpeg_quality: 90, cover_jpg: false, replaygain: "off", verify: true, playlist: false, codec: "opus", mode: "vbr", bitrate: OPUS_DEFAULT_BITRATE, aac_quality: 1 } as OpusConfig),
        flac_lite: base?.flac_lite ?? ({ enabled: false, base_path: settings.data?.default_bases.flac_lite ?? "", template: "{artist}/{album}/{track:02}. {title}", cover_mode: "source", cover_max_px: 1000, jpeg_quality: 90, cover_jpg: false, replaygain: "off", verify: true, playlist: false, limit_rate: true, limit_depth: true, compression: 8 } as FlacLiteConfig),
      });
    },
    onSuccess: (p) => {
      setSel(p.id);
      void qc.invalidateQueries({ queryKey: ["export-profiles"] });
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  if (profiles.isLoading || !settings.data || !encoders.data)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> Caricamento…
      </p>
    );
  return (
    <div className="grid gap-4 md:grid-cols-[220px_1fr]">
      <SideList items={list} selected={current?.id ?? null} onSelect={setSel} onCreate={(n) => create.mutate(n)} placeholder="Nuovo profilo" />
      <section className="min-w-0">
        {current ? <ProfileEditor profile={current} encoders={encoders.data} settings={settings.data} /> : <EmptyState title="Nessun profilo">Creane uno con il campo «Nuovo profilo».</EmptyState>}
      </section>
    </div>
  );
}

// ------------------------------------------------------------------ encoder profiles

function lameLine(e: EncoderProfile) {
  const a = e.mode === "vbr" ? `-V ${e.vbr_quality} -b ${e.min_bitrate} -B ${e.max_bitrate}` : e.mode === "cbr" ? `--cbr -b ${e.bitrate}` : `--abr ${e.bitrate}`;
  return `lame ${a}${e.crc ? " -p" : ""}`;
}

function EncoderEditor({ profile, settings }: { profile: EncoderProfile; settings: Settings }) {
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
      toast("Profilo encoder salvato");
      inv();
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  useFormGuard({
    id: `encoder:${profile.id}`,
    label: `Profilo encoder «${profile.name}»`,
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
        <Field label="Nome">
          <input className="input" value={draft.name} onChange={(e) => set({ name: e.target.value })} />
        </Field>
        <Field label="Modalità">
          <select className="input" value={draft.mode} onChange={(e) => set({ mode: e.target.value as EncoderProfile["mode"] })}>
            <option value="vbr">VBR</option>
            <option value="cbr">CBR</option>
            <option value="abr">ABR</option>
          </select>
        </Field>
        {draft.mode === "vbr" ? (
          <Field label="Qualità VBR (-V, 0 = migliore)">
            <select className="input" value={draft.vbr_quality} onChange={(e) => set({ vbr_quality: Number(e.target.value) })}>
              {[0, 1, 2, 3, 4, 5, 6, 7, 8, 9].map((q) => (
                <option key={q} value={q}>
                  V{q}
                </option>
              ))}
            </select>
          </Field>
        ) : draft.mode === "cbr" ? (
          br(draft.bitrate, (n) => set({ bitrate: n }), "Bitrate")
        ) : (
          <Field label="Bitrate medio (kbps)">
            <input type="number" min={8} max={320} className="input" value={draft.bitrate} onChange={(e) => set({ bitrate: Number(e.target.value) })} />
          </Field>
        )}
        {draft.mode === "vbr" && br(draft.min_bitrate, (n) => set({ min_bitrate: n }), "Bitrate minimo (-b)")}
        {draft.mode === "vbr" && br(draft.max_bitrate, (n) => set({ max_bitrate: n }), "Bitrate massimo (-B)")}
        <Field label="Versione ID3v2">
          <select className="input" value={draft.id3_version} onChange={(e) => set({ id3_version: e.target.value as "2.3" | "2.4" })}>
            <option value="2.4">2.4 (UTF-8)</option>
            <option value="2.3">2.3 (UTF-16, valori multipli con «/»)</option>
          </select>
        </Field>
      </div>
      <div className="flex flex-wrap gap-4 text-sm">
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={draft.crc} onChange={(e) => set({ crc: e.target.checked })} /> CRC (<code>-p</code>)
        </label>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={draft.id3v1} onChange={(e) => set({ id3v1: e.target.checked })} /> Scrivi anche ID3v1
        </label>
      </div>
      <p className="text-xs text-zinc-500 dark:text-zinc-400">
        Comando: <code>{lameLine(draft)}</code> — canali come sorgente (max 2), sample rate: invariato fino a 48 kHz, 88,2/176,4 → 44,1 kHz, 96/192 → 48 kHz, 24 bit → 16 bit con dither.
      </p>
      <div className="flex gap-2">
        <Button icon={Copy} disabled={dirty} title={dirty ? "Salva prima di duplicare" : ""} onClick={() => dup.mutate()}>
          Duplica
        </Button>
        <Button variant="danger-ghost" icon={Trash2} onClick={() => setConfirmDelete(true)}>
          Elimina profilo
        </Button>
      </div>
      <ConfirmDialog
        open={confirmDelete}
        title={`Eliminare «${profile.name}»?`}
        message="Non è possibile eliminare un profilo usato da un profilo di export."
        confirmLabel="Elimina profilo"
        danger
        onConfirm={() => del.mutate()}
        onCancel={() => setConfirmDelete(false)}
      />
    </div>
  );
}

function EncoderProfiles() {
  const qc = useQueryClient();
  const encoders = useQuery({ queryKey: ["encoder-profiles"], queryFn: api.encoderProfiles });
  const settings = useQuery({ queryKey: ["export-settings"], queryFn: api.exportSettings });
  const [sel, setSel] = useState<number | null>(null);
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
  if (!settings.data)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> Caricamento…
      </p>
    );
  return (
    <div className="grid gap-4 md:grid-cols-[220px_1fr]">
      <SideList items={list} selected={current?.id ?? null} onSelect={setSel} onCreate={(n) => create.mutate(n)} placeholder="Nuovo profilo" />
      <section className="min-w-0">{current && <EncoderEditor profile={current} settings={settings.data} />}</section>
    </div>
  );
}

// ------------------------------------------------------------------ sanitization + general

function GeneralSettings() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["export-settings"], queryFn: api.exportSettings });
  const [rows, setRows] = useState<[string, string][]>([]);
  useEffect(() => {
    if (q.data) {
      setRows(Object.entries(q.data.replacements));
    }
  }, [q.data]);
  const save = useMutation({
    mutationFn: () => api.putExportSettings({ replacements: Object.fromEntries(rows.filter(([k]) => k !== "")) }),
    onSuccess: () => {
      toast("Impostazioni salvate");
      void qc.invalidateQueries({ queryKey: ["export-settings"] });
      void qc.invalidateQueries({ queryKey: ["template-preview"] });
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  useFormGuard({
    id: "sanitize",
    label: "Sanificazione dei nomi",
    dirty: !!q.data && JSON.stringify(rows) !== JSON.stringify(Object.entries(q.data.replacements)),
    saving: save.isPending,
    valid: true,
    save: () => save.mutateAsync(),
    discard: () => q.data && setRows(Object.entries(q.data.replacements)),
  });
  if (!q.data)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> Caricamento…
      </p>
    );
  const setRow = (i: number, v: [string, string]) => setRows(rows.map((r, j) => (j === i ? v : r)));
  return (
    <div className="space-y-4">
      <div className="card space-y-3 p-4">
        <h2 className="text-lg font-semibold">Sanificazione dei nomi</h2>
        <p className="text-sm text-zinc-500 dark:text-zinc-400">
          Sostituzioni applicate a ogni segmento di percorso (compatibile SMB/Windows). Vuoto = carattere rimosso. Niente punti/spazi finali, massimo 255 byte per segmento.
        </p>
        <table className="text-sm">
          <thead>
            <tr className="text-left text-xs text-zinc-500 dark:text-zinc-400">
              <th className="pr-3">Carattere</th>
              <th className="pr-3">Sostituito con</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {rows.map(([k, v], i) => (
              <tr key={i}>
                <td className="pr-3">
                  <input className={`input w-16 text-center font-mono`} maxLength={1} value={k} aria-label="Carattere" onChange={(e) => setRow(i, [e.target.value, v])} />
                </td>
                <td className="pr-3">
                  <input className={`input w-40 font-mono`} value={v} aria-label={`Sostituzione di ${k}`} onChange={(e) => setRow(i, [k, e.target.value])} />
                </td>
                <td>
                  <Button size="sm" variant="ghost" iconOnly icon={X} className="btn-remove" onClick={() => setRows(rows.filter((_, j) => j !== i))} label={`Rimuovi la sostituzione di ${k || "carattere"}`} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="flex gap-2">
          <Button icon={Plus} onClick={() => setRows([...rows, ["", ""]])}>
            Carattere
          </Button>
          <Button onClick={() => setRows(Object.entries(q.data.default_replacements))}>Valori predefiniti</Button>
        </div>
      </div>
    </div>
  );
}

export function ExportSettingsPanel() {
  const [sub, setSub] = useState<"profiles" | "encoders" | "general">("profiles");
  const leave = useLeave();
  return (
    <div className="space-y-4">
      <Tabs
        label="Sezioni dell'export"
        idPrefix="export-settings"
        value={sub}
        onChange={(v) => leave(() => setSub(v))}
        items={[
          { value: "profiles", label: "Profili di export" },
          { value: "encoders", label: "Profili encoder MP3" },
          { value: "general", label: "Sanificazione nomi" },
        ]}
      />
      <TabPanel idPrefix="export-settings" value="profiles" active={sub === "profiles"}>
        <ExportProfiles />
      </TabPanel>
      <TabPanel idPrefix="export-settings" value="encoders" active={sub === "encoders"}>
        <EncoderProfiles />
      </TabPanel>
      <TabPanel idPrefix="export-settings" value="general" active={sub === "general"}>
        <GeneralSettings />
      </TabPanel>
    </div>
  );
}
