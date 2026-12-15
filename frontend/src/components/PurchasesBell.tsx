import { useNavigate } from "@tanstack/react-router";
import { Inbox } from "lucide-react";
import { useRef, useState } from "react";
import { PurchaseList, usePurchases } from "./PurchaseList";
import { Popover, anchorOf, type Anchor } from "./Popover";
import { useWorkspaceLoaded } from "../hooks/useWorkspaceLoaded";
import { useT } from "../i18n";

/** Header bell: the counter of the new purchases (DESIGN 13.6); a click opens the list in a popover, with «Apri»
 * on each (disabled, with the reason, while a workspace is open). Opening one goes to the Workspace. */
export function PurchasesBell() {
  const t = useT();
  const navigate = useNavigate();
  const q = usePurchases();
  const wsOpen = useWorkspaceLoaded();
  const count = q.data?.count ?? 0;
  const [anchor, setAnchor] = useState<Anchor | null>(null);
  // the Popover closes on mousedown outside it, which includes this button: do not reopen on the same click
  const closedAt = useRef(0);
  const close = () => {
    closedAt.current = Date.now();
    setAnchor(null);
  };
  return (
    <>
      <button
        type="button"
        className="btn btn-ghost btn-icon relative"
        aria-haspopup="dialog"
        aria-expanded={anchor !== null}
        aria-label={count ? t("common.newPurchasesN", { n: count }) : t("common.newPurchases")}
        title={t("common.newPurchases")}
        data-testid="purchases-bell"
        onClick={(e) => {
          if (Date.now() - closedAt.current < 250) return;
          const a = anchorOf(e.currentTarget);
          // right-align the panel under the bell (it sits at the right end of the header)
          setAnchor({ ...a, x: (a.right ?? a.x) - 448 });
        }}
      >
        <Inbox size={18} aria-hidden />
        {count > 0 && (
          <span className="absolute -right-1 -top-1 min-w-4 rounded-full bg-indigo-600 px-1 text-center text-[10px] font-semibold leading-4 text-white" data-testid="purchases-count">
            {count > 99 ? "99+" : count}
          </span>
        )}
      </button>
      {anchor && (
        <Popover role="dialog" anchor={anchor} onClose={close} className="max-h-[70vh] w-[28rem] max-w-[calc(100vw-1rem)] overflow-auto" label={t("common.newPurchases")}>
          <PurchaseList
            className=""
            workspaceOpen={wsOpen}
            onOpened={() => {
              close();
              void navigate({ to: "/" });
            }}
          />
        </Popover>
      )}
    </>
  );
}
