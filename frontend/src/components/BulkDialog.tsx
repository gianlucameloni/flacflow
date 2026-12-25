import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { BulkAction, BulkPreview } from "../api/types";
import { COMMON_KEYS, formatValues, isValidKey } from "../grid/tags";
import type { TrackActions } from "../hooks/useTrackActions";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Field } from "./ui/Field";
import { labelMap, useT } from "../i18n";

export interface BulkSpec {
  action: BulkAction;
  tagKey?: string;
}

const TITLES = labelMap<BulkAction>("bulkTitle");


type P = Record<string, unknown>;

function initial(spec: BulkSpec): P {
  switch (spec.action) {
    case "set_value":
      return { tag: spec.tagKey ?? "", value: "", mode: "overwrite" };
    case "find_replace":
      return { tag: spec.tagKey ?? "*", find: "", replace: "", regex: false, case_sensitive: false };
    case "case":
      return { tags: spec.tagKey ? [spec.tagKey] : ["TITLE"], mode: "title" };
    case "rename_tag":
      return { key: spec.tagKey ?? "", new_key: "" };
    case "renumber":
      return { start: 1, pad: 0, set_total: false, per_disc: true };
    case "from_filename":
      return { pattern: "^(?P<track>\\d+) - (?P<title>.+)$", source: "filename", mode: "only_if_empty" };
    case "totals":
      return { overwrite: false };
  }
}

/** Is the form complete enough to ask the server for a preview? */
function ready(action: BulkAction, p: P): boolean {
  switch (action) {
    case "set_value":
      return isValidKey(String(p.tag ?? ""));
    case "find_replace":
      return String(p.find ?? "") !== "";
    case "case":
      return Array.isArray(p.tags) && p.tags.length > 0;
    case "rename_tag":
      return isValidKey(String(p.new_key ?? "")) && String(p.key ?? "") !== "";
    case "from_filename":
      return String(p.pattern ?? "") !== "";
    default:
      return true;
  }
}

export function BulkDialog({
  spec,
  selectedIds,
  visibleIds,
  hiddenTrackIds,
  wholeWorkspace,
  keys,
  actions,
  onClose,
}: {
  spec: BulkSpec | null;
  selectedIds: number[];
  visibleIds: number[];
  hiddenTrackIds?: ReadonlySet<number>;
  wholeWorkspace?: boolean;
  keys: string[];
  actions: TrackActions;
  onClose: () => void;
}) {
  const t = useT();
  const [p, setP] = useState<P>({});
  const [scope, setScope] = useState<"selected" | "visible">("selected");
  const qc = useQueryClient();
  const [previewResult, setPreview] = useState<{ sig: string; data: BulkPreview } | null>(null);
  const [savingRule, setSavingRule] = useState(false);
  const [providerId, setProviderId] = useState<number | null>(null);
  const providers = useQuery({ queryKey: ["providers"], queryFn: api.providers, enabled: savingRule });
  const provider = providers.data?.providers.find((item) => item.id === providerId);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (spec) {
      setP(initial(spec));
      setScope(selectedIds.length > 0 ? "selected" : "visible");
      setPreview(null);
      setError(null);
      setSavingRule(false);
      setProviderId(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [spec]);

  const hiddenLabel = (rows: number[]) => {
    const n = hiddenTrackIds?.size ? rows.filter(id => hiddenTrackIds.has(id)).length : 0;
    return n ? " · " + t("advanced.hidden", { n }) : "";
  };
  const ids = scope === "selected" ? selectedIds : visibleIds;
  const set = (patch: P) => setP((prev) => ({ ...prev, ...patch }));
  const action = spec?.action;

  // live preview (debounced)
  const sig = JSON.stringify([action, p, ids]);
  const preview = previewResult?.sig === sig ? previewResult.data : null;
  const saveRule = useMutation({
    meta: { inline: true },
    mutationFn: (rule: NonNullable<BulkPreview["provider_rule"]> & { provider_id: number }) => api.createRule(rule),
    onSuccess: (_saved, rule) => {
      void qc.invalidateQueries({ queryKey: ["providers"] });
      void qc.invalidateQueries({ queryKey: ["albums"] });
      const name = providers.data?.providers.find((item) => item.id === rule.provider_id)?.name ?? "";
      toast(t("workspace.providerRuleSaved", { name }));
      setSavingRule(false);
      setProviderId(null);
    },
  });
  useEffect(() => {
    if (!action || ids.length === 0 || !ready(action, p)) {
      setPreview(null);
      setError(null);
      return;
    }
    let cancelled = false;
    const h = setTimeout(() => {
      api
        .bulkPreview(action, ids, p)
        .then((r) => {
          if (!cancelled) (setPreview({ sig, data: r }), setError(null));
        })
        .catch((e: Error) => {
          if (!cancelled) (setPreview(null), setError(e.message));
        });
    }, 250);
    return () => {
      cancelled = true;
      clearTimeout(h);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sig]);

  const apply = async () => {
    if (!action) return;
    setBusy(true);
    const res = await actions.bulk(action, ids, p);
    setBusy(false);
    if (res) onClose();
  };

  const tagOptions = [...new Set([...keys, ...COMMON_KEYS])];

  let form: React.ReactNode = null;
  if (action === "set_value") {
    form = (
      <>
        <Field label={t("workspace.tag")}>
          <input className="input" list="bulk-keys" value={String(p.tag ?? "")} onChange={(e) => set({ tag: e.target.value })} aria-label={t("workspace.tag")} />
        </Field>
        <Field label={t("workspace.valueTemplate")}>
          <input
            className="input"
            value={String(p.value ?? "")}
            onChange={(e) => set({ value: e.target.value })}
            placeholder="{artist} - {title}"
            aria-label={t("workspace.value")}
          />
          <Hint>
            {t("workspace.bulkVariables", { v1: "{artist}", v2: "{title}", v3: "{track:02}", v4: "{a|b}", v5: "{cond?testo}" })}
          </Hint>
        </Field>
        <Field label={t("common.mode")}>
          <select className="input" value={String(p.mode)} onChange={(e) => set({ mode: e.target.value })}>
            <option value="overwrite">{t("common.overwrite")}</option>
            <option value="only_if_empty">{t("workspace.onlyIfEmpty")}</option>
          </select>
        </Field>
      </>
    );
  } else if (action === "find_replace") {
    form = (
      <>
        <Field label={t("workspace.tag")}>
          <select className="input" value={String(p.tag)} onChange={(e) => set({ tag: e.target.value })} aria-label={t("workspace.tag")}>
            <option value="*">{t("workspace.allTags")}</option>
            {keys.map((k) => (
              <option key={k} value={k}>
                {k}
              </option>
            ))}
          </select>
        </Field>
        <Field label={t("workspace.find")}>
          <input className="input" value={String(p.find ?? "")} onChange={(e) => set({ find: e.target.value })} aria-label={t("workspace.find")} />
        </Field>
        <Field label={t("workspace.replaceWith")}>
          <input className="input" value={String(p.replace ?? "")} onChange={(e) => set({ replace: e.target.value })} aria-label={t("workspace.replaceWith")} />
          {Boolean(p.regex) && <Hint>{t("workspace.groups1Or")}</Hint>}
        </Field>
        <div className="flex gap-4 text-sm">
          <label className="flex items-center gap-1.5">
            <input type="checkbox" checked={Boolean(p.regex)} onChange={(e) => set({ regex: e.target.checked })} />
            {t("workspace.regularExpression")}
          </label>
          <label className="flex items-center gap-1.5">
            <input type="checkbox" checked={Boolean(p.case_sensitive)} onChange={(e) => set({ case_sensitive: e.target.checked })} />
            {t("workspace.matchCase")}
          </label>
        </div>
      </>
    );
  } else if (action === "case") {
    const sel = new Set(Array.isArray(p.tags) ? (p.tags as string[]) : []);
    const options = [...new Set([...(spec?.tagKey ? [spec.tagKey] : []), "TITLE", "ARTIST", "ALBUM", "ALBUMARTIST", ...keys])];
    form = (
      <>
        <div role="group" aria-labelledby="bulk-case-fields">
          <div id="bulk-case-fields" className="mb-0.5 text-xs font-medium text-zinc-700 dark:text-zinc-300">
            {t("workspace.fields")}
          </div>
          <div className="flex max-h-32 flex-wrap gap-x-4 gap-y-1 overflow-auto text-sm">
            {options.map((k) => (
              <label key={k} className="flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={sel.has(k)}
                  onChange={(e) => set({ tags: e.target.checked ? [...sel, k] : [...sel].filter((x) => x !== k) })}
                />
                {k}
              </label>
            ))}
          </div>
        </div>
        <Field label={t("common.mode")}>
          <select className="input" value={String(p.mode)} onChange={(e) => set({ mode: e.target.value })} aria-label={t("common.mode")}>
            <option value="title">{t("workspace.titleCase")}</option>
            <option value="lower">{t("workspace.lowercase")}</option>
            <option value="upper">{t("workspace.uppercase")}</option>
            <option value="sentence">{t("workspace.sentenceCaseFirst")}</option>
          </select>
        </Field>
      </>
    );
  } else if (action === "rename_tag") {
    form = (
      <>
        <Field label={t("workspace.currentTag")}>
          <input className="input" value={String(p.key ?? "")} readOnly />
        </Field>
        <Field label={t("workspace.newName")}>
          <input className="input" list="bulk-keys" value={String(p.new_key ?? "")} onChange={(e) => set({ new_key: e.target.value })} aria-label={t("workspace.newName")} />
          <Hint>{t("workspace.ifATag")}</Hint>
        </Field>
      </>
    );
  } else if (action === "renumber") {
    form = (
      <>
        <div className="grid grid-cols-2 gap-3">
          <Field label={t("workspace.startNumber")}>
            <input type="number" min={0} className="input" value={Number(p.start)} onChange={(e) => set({ start: Number(e.target.value) })} aria-label={t("workspace.startNumber")} />
          </Field>
          <Field label={t("workspace.digitsZeroPadding")}>
            <select className="input" value={Number(p.pad)} onChange={(e) => set({ pad: Number(e.target.value) })} aria-label={t("workspace.digits")}>
              <option value={0}>{t("workspace.none12")}</option>
              <option value={2}>{t("workspace.2Digits01")}</option>
              <option value={3}>{t("workspace.3Digits001")}</option>
            </select>
          </Field>
        </div>
        <label className="flex items-center gap-1.5 text-sm">
          <input type="checkbox" checked={Boolean(p.per_disc)} onChange={(e) => set({ per_disc: e.target.checked })} />
          {t("workspace.restartForEach")}
        </label>
        <label className="flex items-center gap-1.5 text-sm">
          <input type="checkbox" checked={Boolean(p.set_total)} onChange={(e) => set({ set_total: e.target.checked })} />
          {t("workspace.alsoSetTracktotal")}
        </label>
        <Hint>{t("workspace.followsTheCurrent")}</Hint>
      </>
    );
  } else if (action === "from_filename") {
    form = (
      <>
        <Field label={t("workspace.patternNamedGroups")}>
          <input className={`input font-mono`} value={String(p.pattern ?? "")} onChange={(e) => set({ pattern: e.target.value })} aria-label={t("workspace.pattern")} />
          <Hint>
            {t("workspace.bulkPatternHelp", { example: "^(?P<track>\\d+) - (?P<title>.+)$" })}
          </Hint>
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label={t("workspace.applyTo")}>
            <select className="input" value={String(p.source)} onChange={(e) => set({ source: e.target.value })}>
              <option value="filename">{t("workspace.fileName")}</option>
              <option value="folder">{t("workspace.folderName")}</option>
              <option value="path">{t("workspace.relativePath")}</option>
            </select>
          </Field>
          <Field label={t("common.mode")}>
            <select className="input" value={String(p.mode)} onChange={(e) => set({ mode: e.target.value })}>
              <option value="only_if_empty">{t("workspace.onlyIfEmpty")}</option>
              <option value="overwrite">{t("common.overwrite")}</option>
            </select>
          </Field>
        </div>
      </>
    );
  } else if (action === "totals") {
    form = (
      <>
        <label className="flex items-center gap-1.5 text-sm">
          <input type="checkbox" checked={Boolean(p.overwrite)} onChange={(e) => set({ overwrite: e.target.checked })} />
          {t("workspace.recomputeEvenIf")}
        </label>
        <Hint>{t("workspace.tracktotalPerDisc")}</Hint>
      </>
    );
  }

  const canApply = !busy && !error && ids.length > 0 && (preview?.changed_tracks ?? 0) > 0;

  const title = (
    <>
      {TITLES[spec?.action ?? "set_value"]}
      {spec?.tagKey && spec.action !== "renumber" ? <span className="font-mono text-base text-zinc-500 dark:text-zinc-400"> · {spec.tagKey}</span> : null}
    </>
  );

  return (
    <Dialog
      enterPrimary
      open={spec !== null}
      onClose={onClose}
      title={title}
      size="md"
      busy={busy || saveRule.isPending}
      testId="bulk-dialog"
      footer={
        <>
          {savingRule ? (
            <>
              <Button disabled={saveRule.isPending} onClick={() => { saveRule.reset(); setSavingRule(false); }}>
                {t("common.cancel")}
              </Button>
              <Button
                variant="primary"
                disabled={!provider || !preview?.provider_rule || saveRule.isPending}
                onClick={() => {
                  if (provider && preview?.provider_rule) saveRule.mutate({ ...preview.provider_rule, provider_id: provider.id });
                }}
                data-testid="confirm-provider-rule"
              >
                {t("workspace.confirmProviderRule")}
              </Button>
            </>
          ) : (
            <>
              {preview?.provider_rule && (
                <Button className="mr-auto" disabled={busy} onClick={() => setSavingRule(true)} data-testid="save-provider-rule">
                  {t("workspace.saveProviderRule")}
                </Button>
              )}
              <Button onClick={onClose} disabled={busy}>
                {t("common.cancel")}
              </Button>
              <Button variant="primary" disabled={!canApply} onClick={() => void apply()}>
                {t("common.apply")}
              </Button>
            </>
          )}
        </>
      }
    >
      <fieldset disabled={saveRule.isPending} className="space-y-3">
      <fieldset className="flex flex-wrap gap-4 text-sm" aria-label={t("workspace.rows")}>
        <label className="flex items-center gap-1.5">
          <input type="radio" checked={scope === "selected"} disabled={selectedIds.length === 0} onChange={() => setScope("selected")} />
          {t("workspace.selectedRows", { n: selectedIds.length })}{hiddenLabel(selectedIds)}
        </label>
        <label className="flex items-center gap-1.5">
          <input type="radio" checked={scope === "visible"} disabled={visibleIds.length === 0} onChange={() => setScope("visible")} />
          {t(wholeWorkspace ? "advanced.workspaceTracks" : "workspace.allVisibleRows", { n: visibleIds.length })}{hiddenLabel(visibleIds)}
        </label>
      </fieldset>
      {form}
      </fieldset>
      {savingRule && (
        <section className="space-y-2 rounded-control border border-zinc-200 p-3 dark:border-zinc-700">
          <Field label={t("common.provider")}>
            <select
              className="select"
              value={providerId ?? ""}
              onChange={(e) => setProviderId(e.target.value ? Number(e.target.value) : null)}
              disabled={providers.isLoading || saveRule.isPending}
              data-testid="rule-target-provider"
            >
              <option value="">{t("common.chooseProvider")}</option>
              {providers.data?.providers.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select>
          </Field>
          <p className="text-sm text-zinc-600 dark:text-zinc-400">{t("workspace.providerRuleScope")}</p>
          {(providers.error || saveRule.error) && <Alert tone="error">{(providers.error ?? saveRule.error)?.message}</Alert>}
        </section>
      )}
      <datalist id="bulk-keys">
        {tagOptions.map((k) => (
          <option key={k} value={k} />
        ))}
      </datalist>
      <div className="min-h-16 rounded-chip border border-zinc-200 p-2 text-sm dark:border-zinc-700" data-testid="bulk-preview">
        {error ? (
          <span className="text-red-700 dark:text-red-400">{error}</span>
        ) : !preview ? (
          <span className="text-zinc-500 dark:text-zinc-400">{t("workspace.previewFillIn")}</span>
        ) : (
          <>
            <div className="font-medium">
              {t("workspace.tracksToChangeN", { n: preview.changed_tracks })}
              {action === "find_replace" ? ` · ${t("workspace.occurrencesN", { n: preview.matches })}` : ""}
            </div>
            <ul className="mt-1 max-h-40 space-y-0.5 overflow-auto text-xs">
              {preview.items.slice(0, 40).map((it) => (
                <li key={it.track_id}>
                  <span className="text-zinc-500 dark:text-zinc-400">{it.name}</span>
                  {it.changes.slice(0, 4).map((c) => (
                    <div key={c.key} className="pl-3 font-mono">
                      {c.key}: <span className="text-red-700 line-through dark:text-red-400">{formatValues(c.old) || "∅"}</span>{" "}
                      → <span className="text-green-700 dark:text-green-400">{formatValues(c.new) || "∅"}</span>
                    </div>
                  ))}
                </li>
              ))}
            </ul>
            {preview.warnings.length > 0 && (
              <ul className="mt-1 list-disc pl-5 text-xs text-amber-700 dark:text-amber-400">
                {preview.warnings.slice(0, 5).map((w, i) => (
                  <li key={i}>{t.msg(w)}</li>
                ))}
              </ul>
            )}
          </>
        )}
      </div>
    </Dialog>
  );
}

function Hint({ children }: { children: React.ReactNode }) {
  return <span className="mt-0.5 block text-xs text-zinc-500 dark:text-zinc-400">{children}</span>;
}
