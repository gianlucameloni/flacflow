import { Info } from "lucide-react";
import { useId, useLayoutEffect, useRef, useState } from "react";
import { useT } from "../i18n";

/** Details can be read by hovering, focusing the trigger or pinning them with a click. */
export function SpectrumDetails({ name, rows }: { name: string; rows: [string, string][] }) {
  const t = useT();
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const tooltip = useRef<HTMLSpanElement>(null);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [pinned, setPinned] = useState(false);
  const [dismissed, setDismissed] = useState(false);
  const open = !dismissed && (hovered || focused || pinned);
  useLayoutEffect(() => {
    const button = trigger.current;
    const box = tooltip.current;
    if (!open || !button || !box) return;
    function place() {
      if (!button || !box) return;
      const rect = button.getBoundingClientRect();
      const left = Math.max(8, Math.min(rect.left, window.innerWidth - box.offsetWidth - 8));
      const top = rect.bottom + box.offsetHeight <= window.innerHeight - 8
        ? rect.bottom
        : Math.max(8, rect.top - box.offsetHeight);
      box.style.left = `${left}px`;
      box.style.top = `${top}px`;
    }
    function dismiss(e: KeyboardEvent) {
      if (e.key !== "Escape") return;
      e.preventDefault();
      e.stopPropagation();
      setDismissed(true);
      setPinned(false);
    }
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    window.addEventListener("keydown", dismiss, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
      window.removeEventListener("keydown", dismiss, true);
    };
  }, [open]);
  return (
    <span
      className="relative inline-flex align-middle"
      onPointerEnter={(e) => {
        if (e.pointerType === "touch") return;
        setHovered(true);
        setDismissed(false);
      }}
      onPointerLeave={() => setHovered(false)}
    >
      <button
        ref={trigger}
        type="button"
        className="rounded-chip p-1 text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900 focus-visible:ring-2 focus-visible:ring-indigo-500 dark:text-zinc-400 dark:hover:bg-zinc-800 dark:hover:text-zinc-100"
        aria-label={t("spectrum.detailsFor", { name })}
        aria-describedby={id}
        aria-expanded={open}
        data-testid="spectrum-details"
        onFocus={() => { setFocused(true); setDismissed(false); }}
        onBlur={() => { setFocused(false); setPinned(false); }}
        onClick={() => { setPinned(!pinned); setDismissed(pinned); }}
      >
        <Info size={15} aria-hidden />
      </button>
      <span ref={tooltip} id={id} role="tooltip" hidden={!open} className="fixed z-20 w-80 max-w-[80vw] max-h-[85dvh] overflow-y-auto">
        <span className="block space-y-1 rounded-control border border-zinc-200 bg-white p-3 text-xs font-normal text-zinc-700 shadow-md dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200">
          {rows.map(([label, value]) => (
            <span className="block" key={label}>
              <span className="font-semibold">{label}</span> · <span>{value}</span>
            </span>
          ))}
        </span>
      </span>
    </span>
  );
}
