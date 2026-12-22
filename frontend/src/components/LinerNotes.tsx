import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { AlbumSummary, Tags } from "../api/types";
import { useT } from "../i18n";
import { albumTitle } from "../lib";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Field } from "./ui/Field";

function suggestedUrl(tags: Tags[]) {
  const links = new Set<string>();
  for (const track of tags) {
    for (const [key, values] of Object.entries(track)) {
      if (!["COMMENT", "URL", "WWWAUDIOFILE"].includes(key.toUpperCase())) continue;
      for (const v of values) {
        const match = v.match(/https:\/\/[a-z0-9-]+\.bandcamp\.com\/(album|track)\/[a-z0-9_-]+(?=\s|$|[?#/])/);
        if (match) links.add(match[0]);
      }
    }
  }
  return links.size === 1 ? [...links][0] : "";
}

export function LinerNotes({ album, tags, onClose, onSaved }: {
  tags: Tags[];
  album: AlbumSummary; onClose: () => void; onSaved: () => void;
}) {
  const t = useT();
  const qc = useQueryClient();
  const notes = useQuery({
    queryKey: ["liner-notes", album.id], queryFn: () => api.linerNotes(album.id),
    gcTime: 0, refetchOnWindowFocus: false,
  });
  const [draft, setDraft] = useState<typeof notes.data>();
  const value = draft ?? notes.data;
  const [url, setUrl] = useState(() => suggestedUrl(tags) ?? "");
  const lookup = useMutation({ mutationFn: () => api.bandcampNotes(album.id, url.trim()) });
  const save = useMutation({
    mutationFn: api.saveLinerNotes,
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["albums"] });
      onSaved();
    },
  });
  return (
    <Dialog enterPrimary open title={t("notes.title", { album: albumTitle(album) })} onClose={onClose}
      footer={<>
        <Button onClick={onClose} disabled={save.isPending}>{t("common.cancel")}</Button>
        <Button variant="primary" disabled={!draft || save.isPending} onClick={() => draft && save.mutate({ album: album.id, ...draft })}>
          {draft?.revision && !draft.text.trim() ? t("notes.remove") : t("common.save")}
        </Button>
      </>}>
      <div className="space-y-3">
        <p className="text-sm">{t("notes.help")}</p>
        {value && <>
          <details className="text-sm">
            <summary className="cursor-pointer">{t("notes.bandcamp")}</summary>
            <Field label={t("notes.url")} hint={t("notes.privacy")}>
              <input className="input w-full" maxLength={500} value={url} disabled={lookup.isPending}
                onChange={(e) => { setUrl(e.target.value); lookup.reset(); }} />
            </Field>
            <Button size="sm" disabled={lookup.isPending || !url.trim()} onClick={() => lookup.mutate()}>{t("notes.lookup")}</Button>
            {lookup.error && <p role="alert">{lookup.error.message}</p>}
            {lookup.data && <>
              <strong className="block break-words">{lookup.data.title}</strong>
              <p className="max-h-36 overflow-auto whitespace-pre-wrap break-words">{lookup.data.text}</p>
              <Button size="sm" onClick={() => {
                if (lookup.data) setDraft({ ...value, text: lookup.data.text, source: lookup.data.source });
                lookup.reset();
              }}>{t(value.text ? "notes.replace" : "notes.use")}</Button>
            </>}
          </details>
          <Field label={t("notes.source")}>
            <input className="input w-full" maxLength={500} value={value.source}
              onChange={(e) => setDraft({ ...value, source: e.target.value })} />
          </Field>
          <Field label={t("notes.text")}>
            <textarea className="input w-full" rows={10} maxLength={64000} value={value.text}
              onChange={(e) => setDraft({ ...value, text: e.target.value })} />
          </Field>
        </>}
        {(notes.error || save.error) && <p role="alert">{notes.error?.message ?? save.error?.message}</p>}
      </div>
    </Dialog>
  );
}
