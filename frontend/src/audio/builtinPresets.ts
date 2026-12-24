import type { EqBand, EqSettings } from "./equalizer";
import type { TFn } from "../i18n";
type Preset = Pick<EqSettings, "bands" | "preampDb">;

const band = (type: EqBand["type"], frequency: number, gain: number, q = 1): EqBand => ({ type, frequency, gain, q });

export const PRESETS = {
  flat: { preampDb: 0, bands: [] },
  rock: { preampDb: -6, bands: [band("lowshelf", 110, 4), band("peaking", 500, -2, 0.9), band("highshelf", 4200, 3)] },
  jazz: {
    preampDb: -4,
    bands: [band("lowshelf", 130, 2), band("peaking", 1000, 1.5, 0.8), band("highshelf", 5200, 2)],
  },
  pop: { preampDb: -5, bands: [band("lowshelf", 100, 2), band("peaking", 1800, 3, 0.9), band("highshelf", 7000, 1)] },
  classical: {
    preampDb: -4,
    bands: [band("lowshelf", 140, 1.5), band("peaking", 650, -1.5, 0.8), band("highshelf", 6000, 2)],
  },
} satisfies Record<string, Preset>;

export function presetNames(t: TFn) {
  return {
    flat: t("player.eqFlat"),
    rock: t("player.eqRock"),
    jazz: t("player.eqJazz"),
    pop: t("player.eqPop"),
    classical: t("player.eqClassical"),
  };
}
