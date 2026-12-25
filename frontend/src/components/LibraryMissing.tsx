import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { useT } from "../i18n";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Loading } from "./ui/QueryState";

type Selection = { scope: "albums" | "tracks"; ids: number[] };

export function LibraryMissing({ scope, ids, onRemoved }: Selection & { onRemoved: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const [selection, setSelection] = useState<Selection>();
  const preview = useMutation({ meta: { inline: true }, mutationFn: api.libraryMissing });
  const remove = useMutation({
    meta: { inline: true },
    mutationFn: api.libraryForgetMissing,
    onSuccess: () => {
      setSelection(undefined);
      onRemoved();
      void qc.invalidateQueries({ queryKey: ["library"] });
      void qc.invalidateQueries({ queryKey: ["albums", "library"] });
    },
  });
  const data = preview.data;
  const error = preview.error ?? remove.error;
  function check(input: Selection) {
    setSelection(input);
    remove.reset();
    preview.mutate(input);
  }
  return <>
    <Button size="sm" variant="danger-ghost" onClick={() => check({ scope, ids })}>{t("library.reviewMissing")}</Button>
    {selection && <Dialog open destructive busy={remove.isPending} title={t("library.reviewMissing")}
      onClose={() => setSelection(undefined)} footer={<>
        <Button disabled={remove.isPending} onClick={() => setSelection(undefined)}>{t("common.cancel")}</Button>
        {error ? <Button onClick={() => check(selection)}>{t("common.retry")}</Button> :
          !!data?.paths.length && <Button variant="danger" disabled={remove.isPending}
            onClick={() => remove.mutate({ ...selection, token: data.token })}>{t("library.forget")}</Button>}
      </>}>
      {preview.isPending && <Loading />}
      {error && <p role="alert">{error.message}</p>}
      {data && !error && <>
        <p>{data.paths.length ? t("library.missingCount", { n: data.paths.length, albums: data.albums, checked: data.checked }) : t("library.noneMissing")}</p>
        <p className="text-sm">{t("library.missingHelp")}</p>
        {!!data.paths.length && <ul className="space-y-1 break-all font-mono text-xs">
          {data.paths.map(path => <li key={path}>{path}</li>)}
        </ul>}
      </>}
    </Dialog>}
  </>;
}
