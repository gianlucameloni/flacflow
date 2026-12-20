import type { ReplayGainMode } from "../audio/replayGain";
import { useT } from "../i18n";
import { usePlayer } from "./Player";

export function ReplayGainSetting() {
  const p = usePlayer();
  const t = useT();
  return <label className="flex items-center gap-2">{t("player.replayGain")}
    <select className="select" value={p.replayGain} onChange={(e) => p.setReplayGain(e.target.value as ReplayGainMode)}>
      <option value="off">{t("player.modeOff")}</option>
      <option value="track">{t("player.replayGainTrack")}</option>
      <option value="album">{t("player.replayGainAlbum")}</option>
    </select>
  </label>;
}
