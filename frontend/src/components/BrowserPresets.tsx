import { presetKey, type useEqPresets, type SavedPreset } from "../hooks/useEqPresets";
import { usePersistentState } from "../hooks/usePersistentState";
import { useT } from "../i18n";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";

/** Offer to copy presets created before server-side storage, only with the listener's consent. */
export function BrowserPresets({ store }: { store: ReturnType<typeof useEqPresets> }) {
  const t = useT();
  const [legacy, setLegacy] = usePersistentState<SavedPreset[]>("flacflow.player.eqPresets", []);
  if (!Array.isArray(legacy) || !legacy.length || !legacy.every((p) => typeof p?.name === "string")) return null;
  const names = new Set(store.presets.map((p) => presetKey(p.name)));
  const remaining = legacy.filter((p) => !names.has(presetKey(p.name)));
  const conflicts = legacy.filter((p) => names.has(presetKey(p.name)));
  return <Alert>
    <p>{t("eqStore.browser", { n: legacy.length })}</p>
    {conflicts.length > 0 && <p className="break-all">{t("eqStore.skipped", { names: conflicts.map((p) => p.name).join(", ") })}</p>}
    {!!remaining.length && <Button className="mt-2" size="sm" disabled={store.busy}
      onClick={() => store.save([...store.presets, ...remaining], { onSuccess: () => setLegacy(conflicts) })}>
      {t("eqStore.copy", { n: remaining.length })}
    </Button>}
  </Alert>;
}
