import { ChevronDown } from "lucide-react";
import { type ReactNode, useCallback, useRef, useState } from "react";
import { type Anchor, anchorOf, Popover } from "./Popover";

type Props = {
  primary: boolean;
  action: ReactNode;
  label: string;
  testId: string;
  children: (close: () => void) => ReactNode;
};

/** Keep the main action a real link, including keyboard and new-tab navigation. */
export function GuideSplit({ primary, action, label, testId, children }: Props) {
  const [anchor, setAnchor] = useState<Anchor | null>(null);
  const closing = useRef(false);
  const close = useCallback(() => setAnchor(null), []);
  return (
    <div className="ff-split inline-flex max-w-full items-stretch [&>.btn:first-child]:rounded-r-none [&>.btn:first-child]:whitespace-normal [&>.btn:focus-visible]:z-10">
      {action}
      <button
        type="button"
        className={`btn rounded-l-none px-2 ${primary ? "btn-primary border-l-white/40 dark:border-l-white/40" : "border-l-0"}`}
        aria-label={label}
        title={label}
        aria-haspopup="menu"
        aria-expanded={!!anchor}
        data-testid={testId}
        onClick={event => {
          // Popover closes on document mousedown, before this click.
          if (event.detail && closing.current) return;
          setAnchor(anchor ? null : anchorOf(event.currentTarget));
        }}
        onPointerDown={() => { closing.current = !!anchor; }}
        onKeyDown={event => {
          if (event.key !== "ArrowDown") return;
          event.preventDefault();
          setAnchor(anchorOf(event.currentTarget));
        }}
      >
        <ChevronDown size={16} aria-hidden />
      </button>
      {anchor && <Popover anchor={anchor} label={label} onClose={close} className="w-80 py-1">{children(close)}</Popover>}
    </div>
  );
}
