import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { useT } from "../i18n";
import { Alert } from "./ui/Alert";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Spinner } from "./ui/Spinner";

const STATUS = {
  ready: "autoSimulation.ready",
  blocked: "autoSimulation.blocked",
  manual: "autoSimulation.manual",
  needs_check: "autoSimulation.needsCheck",
} as const;

export function AutoSimulation({ prepared = false }: { prepared?: boolean }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button variant={prepared ? "secondary" : "ghost"} onClick={() => setOpen(true)}>
        {t(prepared ? "autoAssisted.review" : "autoSimulation.open")}
      </Button>
      {open && <SimulationDialog prepared={prepared} onClose={() => setOpen(false)} />}
    </>
  );
}

function SimulationDialog({ onClose, prepared }: { onClose: () => void; prepared: boolean }) {
  const t = useT();
  const query = useQuery({ queryKey: ["automatic-simulation"], queryFn: api.simulateAutomatic, gcTime: 0, retry: false });
  const result = query.data;
  const statusLabel = result?.status === "ready" && (prepared || result.assisted) ? "autoAssisted.ready" : result ? STATUS[result.status] : null;
  return (
    <Dialog
      open
      title={t(prepared ? "autoAssisted.review" : "autoSimulation.title")}
      subtitle={t(prepared ? "autoAssisted.preview" : "autoSimulation.subtitle")}
      size="lg"
      testId="automatic-simulation"
      onClose={onClose}
      footer={<Button onClick={onClose}>{t("common.close")}</Button>}
    >
      {query.isLoading && <p className="flex items-center gap-2 text-sm" role="status"><Spinner /> {t("common.loading")}</p>}
      {query.error && <Alert tone="error">{query.error.message}</Alert>}
      {result && statusLabel && (
        <>
          <Alert tone={result.status === "blocked" ? "warn" : "info"} title={t(statusLabel)}>
            {result.reason && t.msg(result.reason)}
          </Alert>
          {result.profile && (
            <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[auto_1fr]">
              <dt className="text-zinc-500 dark:text-zinc-400">{t("common.exportProfile")}</dt>
              <dd>{result.profile}{result.destinations.length > 0 && ` · ${result.destinations.join(", ")}`}</dd>
              <dt className="text-zinc-500 dark:text-zinc-400">{t("settingsSec.autoColWarnings")}</dt>
              <dd>{t(result.allow_warnings ? "autoSimulation.warningsAllowed" : "autoSimulation.warningsStop")}</dd>
              <dt className="text-zinc-500 dark:text-zinc-400">{t("settingsSec.autoColCleanup")}</dt>
              <dd>{t(result.cleanup === "archive" ? "settings.archiveTheOriginals" : "settings.leaveTheOriginals")}</dd>
            </dl>
          )}
          {!!result.warnings?.length && (
            <ul className="list-disc pl-5 text-sm">
              {result.warnings.map((warning, index) => <li key={index}>{t.msg(warning)}</li>)}
            </ul>
          )}
          <ul className="card divide-y divide-zinc-200 dark:divide-zinc-800">
            {result.albums.map((album) => (
              <li key={album.album_id} className="space-y-1.5 p-3 text-sm" data-testid="simulation-album">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold">{album.album}</span>
                  <span className="text-zinc-500 dark:text-zinc-400">{album.provider ?? t("common.noProvider")}</span>
                  <Badge tone={result.status === "ready" && album.items ? "ok" : "neutral"}>
                    {t(result.status === "ready" && !album.items ? "autoSimulation.noOutputs" : statusLabel)}
                  </Badge>
                </div>
                {album.rule_changes > 0 && <p>{t("autoSimulation.ruleChanges", { n: album.rule_changes })}</p>}
                {album.reasons.length > 0 && (
                  <ul className="list-disc pl-5 text-zinc-600 dark:text-zinc-300">
                    {album.reasons.map((reason, index) => <li key={index}>{t.msg(reason)}</li>)}
                  </ul>
                )}
                {album.outputs.length > 0 && (
                  <details>
                    <summary className="cursor-pointer">{t("autoSimulation.outputs", { n: album.outputs.length })}</summary>
                    <ul className="mt-1 space-y-1">
                      {album.outputs.map((output) => (
                        <li key={`${output.destination}:${output.path}`} className="break-all font-mono text-xs">
                          {output.destination} · {output.path}
                          {output.exists && <span className="text-amber-700 dark:text-amber-400"> · {t("autoSimulation.occupied")}</span>}
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </Dialog>
  );
}
