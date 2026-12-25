import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { useT } from "../i18n";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Field } from "./ui/Field";
import { Loading } from "./ui/QueryState";

export function AccurateRipPanel({ albumId }: { albumId: number }) {
  const t = useT();
  const [file, setFile] = useState<File | null>(null);
  const disc = useQuery({ queryKey: ["accuraterip-disc", albumId], queryFn: () => api.accurateRipDisc(albumId), retry: false });
  const check = useMutation({ meta: { inline: true }, mutationFn: (reference: File) => api.accurateRipCheck(albumId, reference) });
  const result = check.data;
  return (
    <section className="space-y-2 border-t border-zinc-200 pt-3 text-sm dark:border-zinc-700" aria-labelledby="accuraterip-heading">
      <h3 id="accuraterip-heading" className="font-semibold">{t("accuraterip.title")}</h3>
      {disc.isLoading && <Loading />}
      {disc.error && <p>{disc.error.message}</p>}
      {disc.data && (
        <>
          <p>{t("accuraterip.referenceHelp")}</p>
          <p><code className="break-all">{disc.data.filename}</code></p>
          <div className="flex flex-wrap items-end gap-2">
            <Field label={t("accuraterip.file")}>
              <input type="file" accept=".bin" className="input max-w-full" disabled={check.isPending} onChange={(e) => {
                setFile(e.target.files?.[0] ?? null);
                check.reset();
              }} />
            </Field>
            <Button disabled={!file || check.isPending} onClick={() => file && check.mutate(file)}>{t("accuraterip.check")}</Button>
          </div>
          {check.isPending && <p role="status">{t("accuraterip.running")}</p>}
          {check.error && <Alert tone="error">{check.error.message}</Alert>}
          {result && (
            <div className="space-y-1" role="status">
              <p>{result.version === null ? t("accuraterip.noMatch") : t("accuraterip.match", { n: result.version })}</p>
              {result.version !== null && <p>{t("accuraterip.confidence", { n: Math.min(...result.confidence) })}</p>}
              <p className="text-xs text-zinc-600 dark:text-zinc-400">{t("accuraterip.scope")}</p>
            </div>
          )}
        </>
      )}
    </section>
  );
}
