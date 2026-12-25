import { useListeners } from "../audio/listeners";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { api } from "../api/client";
import type { LastfmState } from "../api/types";
import { listeningOptionsKey } from "../audio/sharedListening";
import { useT } from "../i18n";
import { errMsg } from "./SettingsShell";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Field } from "./ui/Field";
import { Loading } from "./ui/QueryState";

const queryKey = ["lastfm"];
const muted = "text-sm text-zinc-500 dark:text-zinc-400";

export function LastfmSettings() {
  const t = useT();
  const qc = useQueryClient();
  const original = useListeners().profiles.find(row => row.id === 1);
  const state = useQuery({ queryKey, queryFn: api.lastfm, refetchOnWindowFocus: true });
  const [key, setKey] = useState("");
  const [secret, setSecret] = useState("");
  const [authorizeUrl, setAuthorizeUrl] = useState<string>();
  const run = useMutation({
    meta: { inline: true },
    mutationFn: (action: () => Promise<LastfmState>) => action(),
    onSuccess: async (next) => {
      qc.setQueryData(queryKey, next);
      setAuthorizeUrl(undefined);
      // The player reads this to decide whether to measure playback.
      await qc.invalidateQueries({ queryKey: listeningOptionsKey });
    },
  });
  const connect = useMutation({ meta: { inline: true }, mutationFn: api.connectLastfm, onSuccess: ({ url }) => setAuthorizeUrl(url) });
  const busy = run.isPending || connect.isPending;
  const data = state.data;
  const error = run.error ?? connect.error ?? state.error;
  const act = (action: () => Promise<LastfmState>) => { connect.reset(); run.mutate(action); };

  function save(event: FormEvent) {
    event.preventDefault();
    act(async () => {
      const next = await api.saveLastfmCredentials({ api_key: key.trim() || undefined, secret: secret.trim() || undefined });
      setKey("");
      setSecret("");
      return next;
    });
  }

  const ready = !!data && data.api_key !== "none" && data.secret !== "none";
  const managed = data?.api_key === "env" && data.secret === "env";
  return (
    <section className="card space-y-3 p-4" data-testid="lastfm-settings">
      <h3 className="text-base font-semibold">{t("lastfm.title")}</h3>
      <p className="text-sm">{t("lastfm.scope")}</p>
      <p className={muted}>{t("lastfm.subsonic")}</p>
      <p className={muted}>{t("lastfm.help")}</p>
      {error && <Alert tone="error">{errMsg(error)}</Alert>}
      {state.isPending && <Loading />}
      {data && <>
        {managed ? <p className={muted}>{t("lastfm.fromEnv")}</p> : (
          <form className="space-y-3" onSubmit={save}>
            <p className={muted}>
              {t.rich("lastfm.keyHelp", {
                link: <a className="link" href="https://www.last.fm/api/accounts" target="_blank" rel="noopener noreferrer">{t("lastfm.keyLink")}</a>,
              })}
            </p>
            {([
              ["api_key", "lastfm.apiKey", key, setKey],
              ["secret", "lastfm.secret", secret, setSecret],
            ] as const).map(([name, label, value, change]) => (
              <Field key={name} label={t(label)}>
                <input className="input w-full font-mono" type="password" autoComplete="off" spellCheck={false} maxLength={100}
                  value={value} disabled={busy || data[name] === "env"} data-testid={`lastfm-${name}`} aria-label={t(label)}
                  placeholder={data[name] === "none" ? undefined : t(data[name] === "env" ? "lastfm.valueEnv" : "lastfm.valueSaved")}
                  onChange={(event) => change(event.target.value)} />
              </Field>
            ))}
            <div className="flex flex-wrap gap-2">
              <Button type="submit" disabled={busy || (!key.trim() && !secret.trim())}>{t("lastfm.saveKey")}</Button>
              {(data.api_key === "setting" || data.secret === "setting") && (
                <Button variant="danger-ghost" disabled={busy}
                  onClick={() => act(() => api.saveLastfmCredentials({ api_key: "", secret: "" }))}>{t("lastfm.removeKey")}</Button>
              )}
            </div>
          </form>
        )}
        {(data.api_key !== "none" || data.suggestions) && <>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={data.suggestions} disabled={busy}
              onChange={(event) => { const next = event.target.checked; act(() => api.setLastfmSuggestions(next)); }} />
            {t("lastfm.suggestions")}
          </label>
          {data.suggestions_review && <Alert tone="info">{t("similar.review")}</Alert>}
          <p className={muted}>{t("lastfm.suggestionsHelp")}</p>
        </>}
        {data.error && <Alert tone="warn">{t(data.error === "credentials" ? "be.lastfm.credentials" : "be.lastfm.reconnect")}</Alert>}
        {data.user && <p className="text-sm">{t("lastfm.connected", { user: data.user })}</p>}
        {authorizeUrl ? (
          <div className="space-y-2" data-testid="lastfm-authorize">
            <p className="text-sm">{t("lastfm.authorizeHelp")}</p>
            <div className="flex flex-wrap items-center gap-3">
              <a className="link text-sm" href={authorizeUrl} target="_blank" rel="noopener noreferrer">{t("lastfm.openAuthorization")}</a>
              <Button variant="primary" disabled={busy} onClick={() => act(api.completeLastfm)}>{t("lastfm.complete")}</Button>
              <Button disabled={busy} onClick={() => { run.reset(); setAuthorizeUrl(undefined); }}>{t("common.cancel")}</Button>
            </div>
          </div>
        ) : (
          <div className="flex flex-wrap gap-2">
            {(!data.user || data.error) && (
              <Button disabled={!ready || busy} onClick={() => { run.reset(); connect.mutate(); }}>
                {t(data.user ? "lastfm.reconnect" : "lastfm.connect")}
              </Button>
            )}
            {data.user && <Button variant="danger-ghost" disabled={busy} onClick={() => act(api.disconnectLastfm)}>{t("lastfm.disconnect")}</Button>}
          </div>
        )}
        {data.user && <>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={data.enabled} disabled={busy}
              onChange={(event) => { const next = event.target.checked; act(() => api.setLastfmEnabled(next)); }} />
            {t("lastfm.enable")}
          </label>
          {original && <p className="break-words text-sm">{t("listeners.lastfm", { name: original.name })}</p>}
          <p className={muted}>{t("lastfm.excludeBrowser")}</p>
          {data.pending > 0 && <p className={muted} role="status">{t("lastfm.pending", { n: data.pending })}</p>}
        </>}
      </>}
    </section>
  );
}
