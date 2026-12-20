import { ArrowDown, ArrowUp } from "lucide-react";
import { usePersistentState } from "../hooks/usePersistentState";
import { useT } from "../i18n";
import { Button } from "./ui/Button";

export const shelves = ["resume", "recent", "forgotten", "unplayed", "favorites", "genres", "decades", "hires"] as const;
type Shelf = typeof shelves[number];
type Preferences = { start: boolean; order: Shelf[]; hidden: Shelf[] };

export function useDiscoverySettings() {
  return usePersistentState<Preferences>("flacflow.library.discovery", { start: false, order: [...shelves], hidden: [] });
}

export function DiscoverySettings() {
  const t = useT();
  const [prefs, save] = useDiscoverySettings();
  function move(i: number, delta: number) {
    const order = [...prefs.order];
    order.splice(i + delta, 0, ...order.splice(i, 1));
    save({ ...prefs, order });
  }
  return <section className="card space-y-3 p-4">
    <h3 className="font-semibold">{t("discover.home")}</h3>
    <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={prefs.start}
      onChange={e => save({ ...prefs, start: e.target.checked })} />{t("discover.start")}</label>
    <p className="text-sm opacity-80">{t("discover.help")}</p>
    {prefs.order.map((key, i) => {
      const title = t(`discover.${key}`);
      return <div key={key} className="flex max-w-lg items-center gap-2">
        <label className="flex flex-1 items-center gap-2 text-sm"><input type="checkbox" checked={!prefs.hidden.includes(key)}
          onChange={e => save({ ...prefs, hidden: e.target.checked ? prefs.hidden.filter(k => k !== key) : [...prefs.hidden, key] })} />{title}</label>
        <Button size="sm" iconOnly icon={ArrowUp} disabled={!i} label={t("shared.moveUp", { title })} onClick={() => move(i, -1)} />
        <Button size="sm" iconOnly icon={ArrowDown} disabled={i === prefs.order.length - 1} label={t("shared.moveDown", { title })} onClick={() => move(i, 1)} />
      </div>;
    })}
  </section>;
}
