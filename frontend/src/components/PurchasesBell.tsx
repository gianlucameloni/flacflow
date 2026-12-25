import { useNavigate } from "@tanstack/react-router";
import { Inbox } from "lucide-react";
import { useState } from "react";
import { useWorkspaceLoaded } from "../hooks/useWorkspaceLoaded";
import { useT } from "../i18n";
import { PurchaseList, usePurchases } from "./PurchaseList";

export function PurchasesBell() {
  const t = useT();
  const navigate = useNavigate();
  const count = usePurchases().data?.count ?? 0;
  const wsOpen = useWorkspaceLoaded();
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        type="button"
        className="btn btn-ghost btn-icon relative"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={count ? t("common.newPurchasesN", { n: count }) : t("purchases.title")}
        title={t("purchases.title")}
        data-testid="purchases-bell"
        onClick={() => setOpen(true)}
      >
        <Inbox size={18} aria-hidden />
        {count > 0 && (
          <span className="absolute -right-1 -top-1 min-w-4 rounded-full bg-indigo-600 px-1 text-center text-[0.625rem] font-semibold leading-4 text-(--on-accent)" data-testid="purchases-count">
            {count > 99 ? "99+" : count}
          </span>
        )}
      </button>
      {open && (
        <PurchaseList
          workspaceOpen={wsOpen}
          onClose={() => setOpen(false)}
          onOpened={() => {
            setOpen(false);
            void navigate({ to: "/" });
          }}
        />
      )}
    </>
  );
}
