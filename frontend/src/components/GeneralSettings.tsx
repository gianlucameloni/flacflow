import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Folder, Plus, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Field } from "./ui/Field";
import { ArchiveRulesEditor, type RuleDraft } from "./ArchiveRulesEditor";
import { ExportFolderPicker } from "./ExportFolderPicker";
import { Spinner } from "./ui/Spinner";
import { useFormGuard } from "../hooks/useUnsaved";
import { setLangChoice, useLangChoice, useT, type LangChoice, type MsgText } from "../i18n";


const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));
const draftsOf = (rs: { source: string; destination: string; keep_from: RuleDraft["keep_from"] }[]): RuleDraft[] =>
  rs.map((r) => ({ source: r.source, destination: r.destination, keep_from: r.keep_from }));
// i18n-ignore (the literal placeholders shown in the messages)
const FMT_VARS = { original: "{original}", international: "{international}" };
// i18n-ignore (sample folder names)
const EXAMPLES = ["CD1", "CD 2", "Disc 3", "Disk 04", "Disc 1 - Live", "Bonus", "Volume 2"];
// i18n-ignore (a tag name: printable ASCII except "=", like the backend and the Edit panel)
const TAG_NAME = /^[\x20-\x3c\x3e-\x7d]+$/;

export function GeneralSettingsPanel() {
  const [langChoice] = useLangChoice();
  const t = useT();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["general-settings"], queryFn: api.generalSettings });
  const [regex, setRegex] = useState("");
  const [covers, setCovers] = useState("");
  const [auto, setAuto] = useState(false);
  const [dsdRate, setDsdRate] = useState<"auto" | "88.2" | "176.4">("auto");
  const [coverMin, setCoverMin] = useState("500");
  const [archiveDir, setArchiveDir] = useState("");
  const [rules, setRules] = useState<RuleDraft[]>([]);
  const [retention, setRetention] = useState("90");
  const [interval, setIntervalMin] = useState("5");
  const [threshold, setThreshold] = useState("0.7");
  const [margin, setMargin] = useState("0.2");
  const [intlFormat, setIntlFormat] = useState("");
  const [albumFields, setAlbumFields] = useState<string[]>([]);
  const [newField, setNewField] = useState("");
  const [discogs, setDiscogs] = useState("");
  const [picking, setPicking] = useState(false);
  const [examples, setExamples] = useState(EXAMPLES.join("\n"));
  const [test, setTest] = useState<{ ok: boolean; error?: MsgText; results: { name: string; disc: number | null }[] } | null>(null);

  useEffect(() => {
    if (q.data) {
      setRegex(q.data.disc_regex);
      setCovers(q.data.cover_names.join(", "));
      setAuto(q.data.auto_analyze);
      setDsdRate(q.data.dsd_rate);
      setCoverMin(String(q.data.cover_min_side));
      setArchiveDir(q.data.archive_dir);
      setRules(draftsOf(q.data.archive_rules));
      setRetention(String(q.data.history_retention_days));
      setIntervalMin(String(q.data.purchases_interval_min));
      setThreshold(String(q.data.detect_threshold));
      setMargin(String(q.data.detect_margin));
      setIntlFormat(q.data.intl_format);
      setAlbumFields(q.data.album_fields);
      setDiscogs("");
    }
  }, [q.data]);

  // live test, debounced
  useEffect(() => {
    const names = examples.split("\n").map((s) => s.trim()).filter(Boolean);
    const t = setTimeout(() => {
      api.testDiscRegex(regex, names).then(setTest).catch((e) => setTest({ ok: false, error: errMsg(e), results: [] }));
    }, 250);
    return () => clearTimeout(t);
  }, [regex, examples]);

  const intervalNum = /^\d+$/.test(interval.trim()) ? Number(interval.trim()) : NaN;
  const intervalOk = Number.isInteger(intervalNum) && intervalNum >= 0 && intervalNum <= 1440;
  const coverMinNum = /^\d+$/.test(coverMin.trim()) ? Number(coverMin.trim()) : NaN;
  const coverMinOk = Number.isInteger(coverMinNum) && coverMinNum <= 10000;
  const frac = (v: string) => {
    const n = Number(v.replace(",", "."));
    return v.trim() !== "" && n > 0 && n <= 1 ? n : NaN;
  };
  const thrNum = frac(threshold);
  const marginNum = frac(margin);
  const detectOk = !Number.isNaN(thrNum) && !Number.isNaN(marginNum);
  const retentionNum = /^\d+$/.test(retention.trim()) ? Number(retention.trim()) : NaN;
  const retentionOk = Number.isInteger(retentionNum) && retentionNum >= 0;
  const intlFormatOk = intlFormat.includes("{original}") && intlFormat.includes("{international}");
  const rulesOk = rules.every((r) => r.source.trim() !== "" && r.destination.trim() !== "");
  const rulesDirty = !!q.data && JSON.stringify(rules) !== JSON.stringify(draftsOf(q.data.archive_rules));
  const newFieldKey = newField.trim().toUpperCase();
  const newFieldOk = newFieldKey === "" || TAG_NAME.test(newFieldKey);
  const addField = () => {
    if (newFieldKey === "" || !newFieldOk) return;
    if (!albumFields.includes(newFieldKey)) setAlbumFields([...albumFields, newFieldKey]);
    setNewField("");
  };
  const moveField = (i: number, dir: -1 | 1) => {
    const j = i + dir;
    if (j < 0 || j >= albumFields.length) return;
    const next = [...albumFields];
    [next[i], next[j]] = [next[j] as string, next[i] as string];
    setAlbumFields(next);
  };
  const names = covers.split(",").map((s) => s.trim()).filter(Boolean);
  const save = useMutation({
    mutationFn: () => api.putGeneralSettings({ disc_regex: regex, cover_names: names, auto_analyze: auto, dsd_rate: dsdRate, cover_min_side: coverMinOk ? coverMinNum : undefined, archive_dir: archiveDir.trim(), archive_rules: rulesDirty && rulesOk ? rules.map((r) => ({ ...r, source: r.source.trim(), destination: r.destination.trim() })) : undefined, history_retention_days: retentionOk ? retentionNum : undefined, purchases_interval_min: intervalOk ? intervalNum : undefined, detect_threshold: detectOk ? thrNum : undefined, detect_margin: detectOk ? marginNum : undefined, intl_format: intlFormatOk ? intlFormat : undefined, album_fields: albumFields, discogs_token: discogs.trim() !== "" ? discogs.trim() : undefined }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["purchases"] });
      toast(t("common.settingsSaved"));
      void qc.invalidateQueries({ queryKey: ["general-settings"] });
      void qc.invalidateQueries({ queryKey: ["export-settings"] });
      void qc.invalidateQueries({ queryKey: ["cleanup-preview"] });
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  const clearToken = useMutation({
    mutationFn: () => api.putGeneralSettings({ discogs_token: "" }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["general-settings"] }),
    onError: (e) => toast(errMsg(e), "error"),
  });
  const d = q.data;
  const dirty = !!d && (regex !== d.disc_regex || (intlFormatOk && intlFormat !== d.intl_format) || discogs.trim() !== "" || auto !== d.auto_analyze || dsdRate !== d.dsd_rate || (coverMinOk && coverMinNum !== d.cover_min_side) || archiveDir.trim() !== d.archive_dir || rulesDirty || (retentionOk && retentionNum !== d.history_retention_days) || (intervalOk && intervalNum !== d.purchases_interval_min) || (detectOk && (thrNum !== d.detect_threshold || marginNum !== d.detect_margin)) || JSON.stringify(albumFields) !== JSON.stringify(d.album_fields) || JSON.stringify(names) !== JSON.stringify(d.cover_names));
  useFormGuard({
    id: "general",
    label: t("settings.generalSettings"),
    dirty,
    saving: save.isPending,
    valid: (test === null || test.ok) && intervalOk && detectOk && coverMinOk && retentionOk && rulesOk && intlFormatOk,
    save: () => save.mutateAsync(),
    discard: () => {
      if (!d) return;
      setRegex(d.disc_regex);
      setCovers(d.cover_names.join(", "));
      setAuto(d.auto_analyze);
      setDsdRate(d.dsd_rate);
      setCoverMin(String(d.cover_min_side));
      setArchiveDir(d.archive_dir);
      setRules(draftsOf(d.archive_rules));
      setRetention(String(d.history_retention_days));
      setIntervalMin(String(d.purchases_interval_min));
      setThreshold(String(d.detect_threshold));
      setMargin(String(d.detect_margin));
      setIntlFormat(d.intl_format);
      setAlbumFields(d.album_fields);
      setDiscogs("");
    },
  });
  if (!d)
    return (
      <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
        <Spinner /> {t("common.loading")}
      </p>
    );

  return (
    <div className="space-y-4" data-testid="general-settings">
      <div className="card space-y-3 p-4">
        <h2 className="text-lg font-semibold">{t("settings.language")}</h2>
        <Field label={t("settings.interfaceLanguage")} hint={t("settings.languageHint")}>
          <select className="select w-auto" value={langChoice} onChange={(e) => setLangChoice(e.target.value as LangChoice)} data-testid="language-select">
            <option value="auto">{t("settings.languageAuto")}</option>
            <option value="it">Italiano</option>
            <option value="en">English</option>
          </select>
        </Field>
      </div>
      <Alert tone="info">{t("settings.changesApplyFrom")}</Alert>
      <div className="card space-y-3 p-4">
        <h2 className="text-lg font-semibold">{t("settings.scan")}</h2>
        <Field
          label={t("settings.discFolderRegex")}
          hint={t("settings.aMatchingSubfolder")}
        >
          <div className="flex items-center gap-2">
            <input
              className={`input font-mono ${test && !test.ok ? "!border-red-500" : ""}`}
              value={regex}
              aria-label={t("settings.discRegex")}
              onChange={(e) => setRegex(e.target.value)}
            />
            <Button onClick={() => setRegex(d.default_disc_regex)} disabled={regex === d.default_disc_regex}>
              {t("common.defaults")}
            </Button>
          </div>
          {test && !test.ok && <span className="mt-1 block text-xs text-red-700 dark:text-red-400">{t.msg(test.error)}</span>}
        </Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={t("settings.sampleNamesOne")}>
            <textarea className={`input h-40 font-mono`} value={examples} onChange={(e) => setExamples(e.target.value)} />
          </Field>
          <div>
            <div className="mb-0.5 text-xs font-medium text-zinc-700 dark:text-zinc-300">{t("settings.result")}</div>
            <ul className="space-y-0.5 text-sm" data-testid="regex-results">
              {(test?.results ?? []).map((r, i) => (
                <li key={i} className="flex gap-2">
                  <code className="min-w-28">{r.name}</code>
                  {r.disc != null ? (
                    <span className="text-green-700 dark:text-green-400">→ {t("settings.discN", { n: r.disc })}</span>
                  ) : (
                    <span className="text-zinc-500 dark:text-zinc-400">{t("settings.isNotA")}</span>
                  )}
                </li>
              ))}
            </ul>
          </div>
        </div>
        <Field
          label={t("settings.imagesTreatedAs")}
          hint={t("settings.fileNamesWithout")}
        >
          <div className="flex items-center gap-2">
            <input className={`input font-mono`} value={covers} aria-label={t("settings.coverNames")} onChange={(e) => setCovers(e.target.value)} />
            <Button onClick={() => setCovers(d.default_cover_names.join(", "))}>{t("common.defaults")}</Button>
          </div>
        </Field>
        <Field
          label={t("settings.coverMinSide")}
          hint={t("settings.coverMinSideHint", { n: d.default_cover_min_side })}
          error={coverMinOk ? undefined : t("settings.coverMinSideInvalid")}
        >
          <input
            className="input w-28 tabular-nums"
            inputMode="numeric"
            value={coverMin}
            data-testid="cover-min-side"
            aria-label={t("settings.coverMinSide")}
            onChange={(e) => setCoverMin(e.target.value)}
          />
        </Field>
      </div>
      <div className="card space-y-3 p-4" data-testid="album-fields-settings">
        <h2 className="text-lg font-semibold">{t("settings.albumFields")}</h2>
        <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("settings.albumFieldsHelp")}</p>
        {albumFields.length === 0 && <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("settings.albumFieldsEmpty")}</p>}
        <ol className="space-y-1" data-testid="album-field-list">
          {albumFields.map((k, i) => (
            <li key={k} className="flex items-center gap-1" data-testid="album-field-item" data-key={k}>
              <code className="min-w-0 flex-1 rounded bg-zinc-100 px-2 py-1 text-sm dark:bg-zinc-800">{k}</code>
              <Button size="sm" variant="ghost" iconOnly icon={ArrowUp} label={t("settings.albumFieldUp", { name: k })} disabled={i === 0} onClick={() => moveField(i, -1)} />
              <Button size="sm" variant="ghost" iconOnly icon={ArrowDown} label={t("settings.albumFieldDown", { name: k })} disabled={i === albumFields.length - 1} onClick={() => moveField(i, 1)} />
              <Button size="sm" variant="ghost" iconOnly icon={X} label={t("settings.albumFieldRemove", { name: k })} data-testid="album-field-remove" onClick={() => setAlbumFields(albumFields.filter((x) => x !== k))} />
            </li>
          ))}
        </ol>
        <Field label={t("common.addTag")} error={newFieldOk ? undefined : t("settings.albumFieldInvalid")}>
          <div className="flex items-center gap-2">
            <input
              className="input w-56 font-mono"
              spellCheck={false}
              placeholder={t("settings.albumFieldAdd")}
              value={newField}
              data-testid="album-field-input"
              aria-label={t("common.addTag")}
              onChange={(e) => setNewField(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && addField()}
            />
            <Button icon={Plus} disabled={newFieldKey === "" || !newFieldOk} data-testid="album-field-add" onClick={addField}>
              {t("common.add")}
            </Button>
            <Button onClick={() => setAlbumFields(d.default_album_fields)} disabled={JSON.stringify(albumFields) === JSON.stringify(d.default_album_fields)} data-testid="album-fields-defaults">
              {t("common.defaults")}
            </Button>
          </div>
        </Field>
      </div>
      <div className="card space-y-2 p-4">
        <h2 className="text-lg font-semibold">{t("common.analysis")}</h2>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} data-testid="auto-analyze" />
          {t("settings.analyseAutomaticallyAfter")}
        </label>
        <p className="text-xs text-zinc-500 dark:text-zinc-400">
          {t("settings.spectralAnalysisCutoff")} {t("settings.levelsHelp")}
        </p>
      </div>
      <div className="card space-y-3 p-4" data-testid="sources-settings">
        <h2 className="text-lg font-semibold">{t("settings.otherSources")}</h2>
        <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("settings.otherSourcesHelp")}</p>
        <Field label={t("settings.dsdRate")} hint={t("settings.dsdRateHint")}>
          <select className="select w-auto" value={dsdRate} onChange={(e) => setDsdRate(e.target.value as "auto" | "88.2" | "176.4")} data-testid="dsd-rate" aria-label={t("settings.dsdRate")}>
            <option value="auto">{t("settings.dsdRateAuto")}</option>
            <option value="88.2">{t("settings.dsdRate882")}</option>
            <option value="176.4">{t("settings.dsdRate1764")}</option>
          </select>
        </Field>
      </div>
      <div className="card space-y-3 p-4" data-testid="purchases-settings">
        <h2 className="text-lg font-semibold">{t("common.newPurchases")}</h2>
        <p className="text-xs text-zinc-500 dark:text-zinc-400">
          {t("settings.flacflowLooksNow")}
        </p>
        <Field
          label={t("settings.checkEveryMinutes")}
          hint={t("settings.purchasesIntervalHint", { n: d.default_purchases_interval_min })}
          error={intervalOk ? undefined : t("settings.enterAWhole")}
        >
          <input
            className="input w-28 tabular-nums"
            inputMode="numeric"
            value={interval}
            data-testid="purchases-interval"
            aria-label={t("settings.newPurchasesCheck")}
            onChange={(e) => setIntervalMin(e.target.value)}
          />
        </Field>
      </div>
      <div className="card space-y-3 p-4" data-testid="history-settings">
        <h2 className="text-lg font-semibold">{t("tools.exportHistory")}</h2>
        <Field label={t("tools.keepHistoryFor")} hint={t("tools.retentionHelp", { n: d.default_history_retention_days })} error={retentionOk ? undefined : t("settings.retentionInvalid")}>
          <div className="flex items-center gap-2">
            <input className="input w-24 tabular-nums" inputMode="numeric" value={retention} data-testid="history-retention-days" aria-label={t("tools.keepHistoryFor")} onChange={(e) => setRetention(e.target.value)} />
            <span className="text-sm">{t("tools.days")}</span>
          </div>
        </Field>
      </div>
      <div className="card space-y-3 p-4" data-testid="detect-settings">
        <h2 className="text-lg font-semibold">{t("settings.providerRecognition")}</h2>
        <p className="text-xs text-zinc-500 dark:text-zinc-400">
          {t("settings.eachProviderClue")}
        </p>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field
            label={t("settings.threshold")}
            hint={t("settings.thresholdHint", { n: d.default_detect_threshold })}
            error={Number.isNaN(thrNum) ? t("settings.enterANumber") : undefined}
          >
            <input className="input w-28 tabular-nums" inputMode="decimal" value={threshold} aria-label={t("settings.recognitionThreshold")} data-testid="detect-threshold" onChange={(e) => setThreshold(e.target.value)} />
          </Field>
          <Field
            label={t("settings.marginOverThe")}
            hint={t("settings.marginHint", { n: d.default_detect_margin })}
            error={Number.isNaN(marginNum) ? t("settings.enterANumber") : undefined}
          >
            <input className="input w-28 tabular-nums" inputMode="decimal" value={margin} aria-label={t("settings.recognitionMargin")} data-testid="detect-margin" onChange={(e) => setMargin(e.target.value)} />
          </Field>
        </div>
      </div>
      <div className="card space-y-3 p-4" data-testid="intl-settings">
        <h2 className="text-lg font-semibold">{t("settings.intlTitles")}</h2>
        <p className="text-xs text-zinc-500 dark:text-zinc-400">{t("settings.intlTitlesHelp")}</p>
        <Field label={t("settings.intlFormat")} hint={t("settings.intlFormatHint", { ...FMT_VARS, fmt: d.default_intl_format })} error={intlFormatOk ? undefined : t("settings.intlFormatInvalid", FMT_VARS)}>
          <div className="flex items-center gap-2">
            <input className="input font-mono" value={intlFormat} spellCheck={false} data-testid="intl-format" aria-label={t("settings.intlFormat")} onChange={(e) => setIntlFormat(e.target.value)} />
            <Button onClick={() => setIntlFormat(d.default_intl_format)} disabled={intlFormat === d.default_intl_format}>
              {t("common.defaults")}
            </Button>
          </div>
        </Field>
        <Field
          label={t("settings.discogsToken")}
          hint={d.discogs_token === "env" ? t("settings.discogsTokenEnv") : t("settings.discogsTokenHint")}
        >
          <div className="flex items-center gap-2">
            <input
              className="input w-80 font-mono"
              type="password"
              autoComplete="off"
              spellCheck={false}
              value={discogs}
              disabled={d.discogs_token === "env"}
              data-testid="discogs-token"
              aria-label={t("settings.discogsToken")}
              placeholder={d.discogs_token === "setting" ? t("settings.tokenSet") : t("settings.tokenNotSet")}
              onChange={(e) => setDiscogs(e.target.value)}
            />
            <span className="text-xs text-zinc-500 dark:text-zinc-400" data-testid="discogs-token-state">
              {d.discogs_token === "env" ? t("settings.tokenFromEnv") : d.discogs_token === "setting" ? t("settings.tokenSet") : t("settings.tokenNotSet")}
            </span>
            {d.discogs_token === "setting" && (
              <Button onClick={() => clearToken.mutate()} data-testid="discogs-token-clear">
                {t("common.remove")}
              </Button>
            )}
          </div>
        </Field>
      </div>
      <div className="card space-y-3 p-4" data-testid="archive-settings">
        <h2 className="text-lg font-semibold">{t("settings.archiveOfOriginals")}</h2>
        <p className="text-xs text-zinc-500 dark:text-zinc-400">
          {t("settings.archiveOriginalsClean")}
        </p>
        {d.archive_roots.length === 0 ? (
          <Alert tone="info" data-testid="archive-no-roots">
            {t.rich("settings.noArchiveRoots", { mount: <code>/mnt/user/Music/Originali:/archive</code>, env: <code>FLACFLOW_ARCHIVE_ROOTS=/archive</code> })}
          </Alert>
        ) : (
          <>
            {d.archive_roots.map((r) => (
              <Alert key={r.path} tone={r.error ? "error" : r.warning ? "warn" : "info"}>
                <span className="font-mono">{r.path}</span>: {r.error ? t.msg(r.error) : r.warning ? t.msg(r.warning) : t("settings.archiveRootAvailable")}
              </Alert>
            ))}
            {d.archive_error && <Alert tone="error" data-testid="archive-error">{t("settings.archiveFolderUnusable", { error: t.msg(d.archive_error) })}</Alert>}
            <Field label={t("settings.archiveFolder")} hint={t("settings.emptyArchivingNot")}>
              <div className="flex gap-2">
                <input
                  className="input font-mono"
                  spellCheck={false}
                  value={archiveDir}
                  data-testid="archive-dir"
                  aria-label={t("settings.archiveFolder")}
                  placeholder={t("settings.notConfigured")}
                  onChange={(e) => setArchiveDir(e.target.value)}
                />
                <Button className="whitespace-nowrap" icon={Folder} data-testid="pick-archive" onClick={() => setPicking(true)}>
                  {t("common.browse")}
                </Button>
                <Button onClick={() => setArchiveDir("")} disabled={archiveDir === ""} data-testid="archive-clear">
                  {t("common.remove")}
                </Button>
              </div>
            </Field>
            <ArchiveRulesEditor
              rules={rules}
              stored={d.archive_rules}
              onChange={setRules}
              defaultDestination={archiveDir || (d.archive_roots.length === 1 ? (d.archive_roots[0]?.path ?? "") : "")}
            />
            {!rulesOk && <p className="text-xs text-red-700 dark:text-red-400" data-testid="archive-rules-incomplete">{t("settings.archiveRuleIncomplete")}</p>}
          </>
        )}
      </div>
      <ExportFolderPicker
        open={picking}
        kind="archive"
        initial={archiveDir || (d.archive_roots.length === 1 ? (d.archive_roots[0]?.path ?? "") : "")}
        title={t("settings.archiveFolder")}
        onCancel={() => setPicking(false)}
        onPick={(p) => {
          setArchiveDir(p);
          setPicking(false);
        }}
      />
    </div>
  );
}
