import { Link } from "@tanstack/react-router";
import { useState } from "react";
import { type Review, reviewLabels, useReviews } from "../api/reviews";
import { useT } from "../i18n";
import { ConflictAnalysis } from "./ConflictAnalysis";
import { ExportAudit } from "./ExportAudit";
import { LibraryInspection } from "./LibraryInspection";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";

export function RecentChecks() {
  const t = useT();
  const { recent } = useReviews(true);
  const [selected, select] = useState<Review>();
  const close = () => select(undefined);
  if (!recent.data?.length && !selected) return null;
  return <section className="card space-y-2 p-4" data-testid="recent-checks">
    <h2 className="font-semibold">{t("reviews.title")}</h2>
    <p className="text-sm">{t("reviews.help")}</p>
    {recent.data?.map(job => {
      const title = t(reviewLabels[job.kind]);
      const to = job.kind === "player" ? "/tools/player-copy" : job.kind === "export" ? "/export" :
        job.kind === "cleanup" ? "/cleanup" : null;
      const testId = "recent-" + job.kind;
      return <div key={job.id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
        {job.status === "error" || job.status === "stopped" ? <span>{title}</span> : to
          ? <Link className="link" data-testid={testId} to={to} state={{ sharedReview: job }}>{title}</Link>
          : <Button size="sm" data-testid={testId} onClick={() => select(job)}>{title}</Button>}
        <span className="text-xs tabular-nums">
          {new Date(job.started * 1000).toLocaleTimeString()} · {t(`reviews.${job.status}`)}
          {job.total > 0 && ` · ${job.done}/${job.total}`}
        </span>
      </div>;
    })}
    {selected?.kind === "audit" && <ExportAudit shared={selected.id} onClose={close} />}
    {selected?.kind === "library" && <LibraryInspection shared={selected.id} onClose={close} />}
    {selected?.kind === "conflicts" && <Dialog open onClose={close} title={t(reviewLabels.conflicts)}>
      <ConflictAnalysis shared={selected.id} />
    </Dialog>}
  </section>;
}
