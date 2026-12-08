import { Link } from "@tanstack/react-router";
import { Inbox } from "lucide-react";
import { usePurchases } from "./PurchaseList";
import { useT } from "../i18n";

/** Header bell: only a counter of the new purchases (DESIGN 13.6); it links to the Workspace, whose empty
 * state lists them with an «Apri» on each (UX review 2, E). */
export function PurchasesBell() {
  const t = useT();
  const q = usePurchases();
  const count = q.data?.count ?? 0;
  return (
    <Link
      to="/"
      className="btn btn-ghost btn-icon relative"
      aria-label={count ? t("common.newPurchasesN", { n: count }) : t("common.newPurchases")}
      title={t("common.newPurchases")}
      data-testid="purchases-bell"
    >
      <Inbox size={18} aria-hidden />
      {count > 0 && (
        <span className="absolute -right-1 -top-1 min-w-4 rounded-full bg-indigo-600 px-1 text-center text-[10px] font-semibold leading-4 text-white" data-testid="purchases-count">
          {count > 99 ? "99+" : count}
        </span>
      )}
    </Link>
  );
}
