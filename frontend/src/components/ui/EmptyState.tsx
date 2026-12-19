import { Inbox } from "lucide-react";
import type { ReactNode } from "react";

/** Placeholder for an empty list / not-yet-loaded area. */
export function EmptyState({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="card space-y-1 p-6 text-center">
      <Inbox className="mx-auto mb-2 text-zinc-500 dark:text-zinc-400" size={28} aria-hidden />
      <p className="text-sm font-medium">{title}</p>
      {children && <p className="text-sm text-zinc-500 dark:text-zinc-400">{children}</p>}
      {action && <div className="pt-2">{action}</div>}
    </div>
  );
}
