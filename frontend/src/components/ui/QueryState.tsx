import { useT } from "../../i18n";
import { Alert } from "./Alert";
import { Button } from "./Button";
import { Spinner } from "./Spinner";

export function Loading({ className = "" }: { className?: string }) {
  const t = useT();
  return <p role="status" className={`flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400 ${className}`}>
    <Spinner /> {t("common.loading")}
  </p>;
}

interface Query {
  error: Error | null;
  isFetching: boolean;
  refetch: () => unknown;
}

/** Stands in for content whose data is missing: the failure with a retry, or the loading indicator. */
export function QueryState({ of }: { of: Query[] }) {
  const t = useT();
  const failed = of.filter((q) => q.error);
  if (!failed.length) return <Loading />;
  return <Alert tone="error">
    <p>{[...new Set(failed.map((q) => q.error!.message))].join(" · ")}</p>
    <Button size="sm" className="mt-2" disabled={failed.some((q) => q.isFetching)} onClick={() => { for (const q of failed) void q.refetch(); }}>
      {t("common.retry")}
    </Button>
  </Alert>;
}
