import { playbackFormats, useLibraryFormat } from "./libraryBrowse";
import { Field } from "./ui/Field";
import { ReplayGainSetting } from "./ReplayGainSetting";
import { usePlayer } from "./Player";
import { EqFiles, EqPresetActions } from "./EqFiles";
import { useState } from "react";
import { useEqPresets, type SavedPreset } from "../hooks/useEqPresets";
import { type EqSettings, DEFAULT_EQ } from "../audio/equalizer";
import { BrowserPresets } from "./BrowserPresets";
import { useT } from "../i18n";
import { PlayerEqualizer } from "./PlayerEqualizer";
import { SectionShell } from "./SettingsShell";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";

export function PlaybackSection() {
  const t = useT();
  const player = usePlayer();
  const { format, save } = useLibraryFormat();
  return <SectionShell testId="section-playback" scope="device" related={{ group: "library", section: "equalizer" }} title={t("settingsNav.playback")} intro={t("settingsSec.playbackIntro")} effect={t("player.deviceSettings")}>
    <div className="card space-y-3 p-4">
      <Field label={t("library.playbackFormat")} hint={t("library.playbackFormatHelp")}>
        <select className="select max-w-full" value={format} onChange={event => save(event.target.value)}>
          <option value="">{t("subsonic.automatic")}</option>
          {playbackFormats.map(codec => <option key={codec} value={codec}>{codec}</option>)}
        </select>
      </Field>
      <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={player.gapless}
        onChange={event => player.setGapless(event.target.checked)} />{t("player.gapless")}</label>
      <p className="text-sm opacity-80">{t("player.gaplessHelp")}</p>
      <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={player.rememberQueue}
        onChange={event => player.setRememberQueue(event.target.checked)} />{t("player.rememberQueue")}</label>
      <p className="text-sm opacity-80">{t("player.queueHelp")}</p>
      <div className="text-sm"><ReplayGainSetting /></div>
    </div>
  </SectionShell>;
}

export function EqSection() {
  const t = useT();
  const store = useEqPresets();
  const [draft, setDraft] = useState<EqSettings | null>(null);
  const [name, setName] = useState("");
  const edit = (preset?: SavedPreset) => {
    setName(preset?.name ?? "");
    setDraft(preset ? { enabled: false, bands: preset.bands, preampDb: preset.preampDb } : DEFAULT_EQ);
  };
  return <SectionShell testId="section-equalizer" scope="shared" related={{ group: "library", section: "playback" }} title={t("settingsNav.equalizer")} intro={t("settingsSec.eqIntro")} effect={t("eqStore.effect")}>
    <div className="card space-y-3 p-4">
      <h3 className="font-semibold">{t("eqStore.title")}</h3>
      <p className="text-sm opacity-80">{t("eqStore.intro")}</p>
      <BrowserPresets store={store} />
      {store.error && <Alert tone="error">{store.error.message}</Alert>}
      <EqFiles create={<Button onClick={() => edit()} disabled={store.busy}>{t("eqStore.new")}</Button>} />
      {!store.presets.length && !store.busy && <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("eqStore.empty")}</p>}
      <ul className="divide-y divide-zinc-200 dark:divide-zinc-800">
        {store.presets.map((p) => <li key={p.name} className="flex flex-wrap items-center justify-between gap-3 py-2 text-sm">
          <button type="button" className="link break-all text-left" onClick={() => edit(p)}>{p.name}</button>
          <span className="ml-auto tabular-nums">{t("eqStore.summary", { n: p.bands.length, db: p.preampDb })}</span>
          <EqPresetActions store={store} saved={p} current={p} />
        </li>)}
      </ul>
    </div>
    {draft && <PlayerEqualizer settings={draft} onChange={setDraft} initialName={name} editing
      available onClose={() => setDraft(null)} />}
  </SectionShell>;
}
