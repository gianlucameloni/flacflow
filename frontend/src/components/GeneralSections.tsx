import { CheckThreshold, HistoryDuration, useOptionalNumber } from "./OptionalNumber";
import { MarketEditor } from "./EditionMarkets";
import { ManagedTags } from "./ManagedTags";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Archive, ArrowDown, ArrowRight, ArrowUp, Folder, Plus, Undo2, X } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { Link } from "@tanstack/react-router";
import { api } from "../api/client";
import type { DatePrecision, GeneralSettings, IntlImportMode, IntlPreference } from "../api/types";
import { useT, type MessageKey, type MsgText } from "../i18n";
import { ArchiveRulesEditor, type RuleDraft } from "./ArchiveRulesEditor";
import { ExportFolderPicker } from "./ExportFolderPicker";
import { SectionShell, SettingsLink, errMsg, useGeneral, useGeneralForm } from "./SettingsShell";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Field } from "./ui/Field";
import { QueryState } from "./ui/QueryState";
import { ResetButton } from "./ui/ResetButton";

const draftsOf = (rs: { source: string; destination: string; keep_from: RuleDraft["keep_from"] }[]): RuleDraft[] =>
  rs.map((r) => ({ source: r.source, destination: r.destination, keep_from: r.keep_from }));
// i18n-ignore (the literal placeholders shown in the messages)
const FMT_VARS = { original: "{original}", international: "{international}" };
// i18n-ignore (sample folder names)
const EXAMPLES = ["CD1", "CD 2", "Disc 3", "Disk 04", "Disc 1 - Live", "Bonus", "Volume 2"];
// i18n-ignore (a tag name: printable ASCII except "=", like the backend and the Edit panel)
const TAG_NAME = /^[\x20-\x3c\x3e-\x7d]+$/;

// i18n-ignore (service names)
const COVER_SOURCES = "Cover Art Archive";
// i18n-ignore (service names)
const INTL_SOURCES = "MusicBrainz";
// i18n-ignore (service name)
const LRCLIB = "LRCLIB";

const hint = "text-xs text-zinc-500 dark:text-zinc-400";
const PageLink = ({ to, children }: { to: "/" | "/export" | "/cleanup" | "/tools/history"; children: ReactNode }) => (
  <Link to={to} className="link">
    {children}
  </Link>
);

/** Wraps a section of the former «Generali» tab: waits for the settings, then renders the form with them. */
function WithGeneral({ children }: { children: (d: GeneralSettings) => ReactNode }) {
  const q = useGeneral();
  if (!q.data) return <QueryState of={[q]} />;
  return <>{children(q.data)}</>;
}

/** Whole non-negative number from a text field (NaN when it is not one). */
const wholeOf = (v: string) => (/^\d+$/.test(v.trim()) ? Number(v.trim()) : NaN);

// ------------------------------------------------------------------ albums › recognition

function RecognitionForm({ d }: { d: GeneralSettings }) {
  const t = useT();
  const [threshold, setThreshold] = useState(String(d.detect_threshold));
  const [margin, setMargin] = useState(String(d.detect_margin));
  const reset = () => {
    setThreshold(String(d.detect_threshold));
    setMargin(String(d.detect_margin));
  };
  useEffect(reset, [d]); // eslint-disable-line react-hooks/exhaustive-deps
  const frac = (v: string) => {
    const n = Number(v.replace(",", "."));
    return v.trim() !== "" && n > 0 && n <= 1 ? n : NaN;
  };
  const thrNum = frac(threshold);
  const marginNum = frac(margin);
  const ok = !Number.isNaN(thrNum) && !Number.isNaN(marginNum);
  useGeneralForm({
    id: "general:recognition",
    label: t("settingsNav.recognition"),
    dirty: ok && (thrNum !== d.detect_threshold || marginNum !== d.detect_margin),
    valid: ok,
    body: () => ({ detect_threshold: thrNum, detect_margin: marginNum }),
    reset,
  });
  return (
    <div className="card space-y-3 p-4" data-testid="detect-settings">
      <p className={hint}>{t("settings.eachProviderClue")}</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="space-y-1">
          <Field label={t("settings.threshold")} hint={t("settings.thresholdHint", { n: d.default_detect_threshold })} error={Number.isNaN(thrNum) ? t("settings.enterANumber") : undefined} action={<ResetButton onClick={() => setThreshold(String(d.default_detect_threshold))} disabled={thrNum === d.default_detect_threshold} testId="detect-threshold-default" />}>
            <input className="input w-28 tabular-nums" inputMode="decimal" value={threshold} aria-label={t("settings.recognitionThreshold")} data-testid="detect-threshold" onChange={(e) => setThreshold(e.target.value)} />
          </Field>
        </div>
        <div className="space-y-1">
          <Field label={t("settings.marginOverThe")} hint={t("settings.marginHint", { n: d.default_detect_margin })} error={Number.isNaN(marginNum) ? t("settings.enterANumber") : undefined} action={<ResetButton onClick={() => setMargin(String(d.default_detect_margin))} disabled={marginNum === d.default_detect_margin} testId="detect-margin-default" />}>
            <input className="input w-28 tabular-nums" inputMode="decimal" value={margin} aria-label={t("settings.recognitionMargin")} data-testid="detect-margin" onChange={(e) => setMargin(e.target.value)} />
          </Field>
        </div>
      </div>
      <p className="text-sm">
        {t.rich("settingsSec.recognitionCluesLink", {
          link: (
            <SettingsLink group="albums" section="rules" testId="recognition-clues-link">
              {t("settingsSec.recognitionCluesLinkText")}
            </SettingsLink>
          ),
        })}
      </p>
    </div>
  );
}

export function RecognitionSection() {
  const t = useT();
  return (
    <SectionShell
      testId="section-recognition"
      title={t("settingsNav.recognition")}
      intro={t("settingsSec.recognitionIntro")}
      effect={t.rich("settingsSec.recognitionEffect", { link: <PageLink to="/">{t("common.workspace")}</PageLink> })}
    >
      <WithGeneral>{(d) => <RecognitionForm d={d} />}</WithGeneral>
    </SectionShell>
  );
}

// ------------------------------------------------------------------ albums › reading the source

function SourceForm({ d }: { d: GeneralSettings }) {
  const t = useT();
  const [regex, setRegex] = useState(d.disc_regex);
  const [covers, setCovers] = useState(d.cover_names.join(", "));
  const [dsdRate, setDsdRate] = useState<"auto" | "88.2" | "176.4">(d.dsd_rate);
  const [importMode, setImportMode] = useState(d.intl_import_mode);
  const [examples, setExamples] = useState(EXAMPLES.join("\n"));
  const [test, setTest] = useState<{ ok: boolean; error?: MsgText; results: { name: string; disc: number | null }[] } | null>(null);
  const reset = () => {
    setRegex(d.disc_regex);
    setCovers(d.cover_names.join(", "));
    setDsdRate(d.dsd_rate);
    setImportMode(d.intl_import_mode);
  };
  useEffect(reset, [d]); // eslint-disable-line react-hooks/exhaustive-deps
  // live test, debounced
  useEffect(() => {
    const names = examples.split("\n").map((s) => s.trim()).filter(Boolean);
    const timer = setTimeout(() => {
      api.testDiscRegex(regex, names).then(setTest).catch((e) => setTest({ ok: false, error: errMsg(e), results: [] }));
    }, 250);
    return () => clearTimeout(timer);
  }, [regex, examples]);
  const names = covers.split(",").map((s) => s.trim()).filter(Boolean);
  useGeneralForm({
    id: "general:source",
    label: t("settingsNav.source"),
    dirty: regex !== d.disc_regex || dsdRate !== d.dsd_rate || importMode !== d.intl_import_mode || JSON.stringify(names) !== JSON.stringify(d.cover_names),
    valid: test === null || test.ok,
    body: () => ({ disc_regex: regex, cover_names: names, dsd_rate: dsdRate, intl_import_mode: importMode }),
    reset,
  });
  return (
    <div className="space-y-4" data-testid="sources-settings">
      <Alert tone="info">{t("settings.changesApplyFrom")}</Alert>
      <div className="card space-y-3 p-4">
        <h3 className="text-base font-semibold">{t("settingsSec.sourceFolders")}</h3>
        <Field label={t("settings.discFolderRegex")} hint={t("settings.aMatchingSubfolder")}>
          <div className="flex items-center gap-2">
            <input className={`input font-mono ${test && !test.ok ? "!border-red-500" : ""}`} value={regex} aria-label={t("settings.discRegex")} onChange={(e) => setRegex(e.target.value)} />
            <ResetButton onClick={() => setRegex(d.default_disc_regex)} disabled={regex === d.default_disc_regex} />
          </div>
          {test && !test.ok && <span className="mt-1 block text-xs text-red-700 dark:text-red-400">{t.msg(test.error)}</span>}
        </Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={t("settings.sampleNamesOne")}>
            <textarea className="input h-40 font-mono" value={examples} onChange={(e) => setExamples(e.target.value)} />
          </Field>
          <div>
            <div className="mb-0.5 text-xs font-medium text-zinc-700 dark:text-zinc-300">{t("settings.result")}</div>
            <ul className="space-y-0.5 text-sm" data-testid="regex-results">
              {(test?.results ?? []).map((r, i) => (
                <li key={i} className="flex gap-2">
                  <code className="min-w-28">{r.name}</code>
                  {r.disc != null ? <span className="text-green-700 dark:text-green-400">→ {t("settings.discN", { n: r.disc })}</span> : <span className="text-zinc-500 dark:text-zinc-400">{t("settings.isNotA")}</span>}
                </li>
              ))}
            </ul>
          </div>
        </div>
        <Field label={t("settings.imagesTreatedAs")} hint={t("settings.fileNamesWithout")}>
          <div className="flex items-center gap-2">
            <input className="input font-mono" value={covers} aria-label={t("settings.coverNames")} onChange={(e) => setCovers(e.target.value)} />
            <ResetButton onClick={() => setCovers(d.default_cover_names.join(", "))} />
          </div>
        </Field>
      </div>
      <div className="card space-y-3 p-4">
        <h3 className="text-base font-semibold">{t("settings.otherSources")}</h3>
        <p className={hint}>{t("settings.otherSourcesHelp")}</p>
        <Field label={t("settings.dsdRate")} hint={t("settings.dsdRateHint")}>
          <select className="select w-auto" value={dsdRate} onChange={(e) => setDsdRate(e.target.value as "auto" | "88.2" | "176.4")} data-testid="dsd-rate" aria-label={t("settings.dsdRate")}>
            <option value="auto">{t("settings.dsdRateAuto")}</option>
            <option value="88.2">{t("settings.dsdRate882")}</option>
            <option value="176.4">{t("settings.dsdRate1764")}</option>
          </select>
        </Field>
      </div>
      <div className="card space-y-3 p-4">
        <h3 className="text-base font-semibold">{t("intlImport.title")}</h3>
        <Field label={t("intlImport.setting")} hint={t("intlImport.settingHint")}>
          <select className="select w-auto" value={importMode} onChange={(e) => setImportMode(e.target.value as IntlImportMode)}
            data-testid="intl-import-mode" aria-label={t("intlImport.setting")}>
            <option value="ask">{t("intlImport.ask")}</option>
            <option value="restore">{t("intlImport.automatic")}</option>
            <option value="keep">{t("intlImport.keep")}</option>
          </select>
        </Field>
        <p className={hint}>{t("intlImport.example")}</p>
        <p className={hint}>{t("intlImport.safe")}</p>
      </div>
    </div>
  );
}

export function SourceSection() {
  const t = useT();
  return (
    <SectionShell
      testId="section-source"
      title={t("settingsNav.source")}
      intro={t("settingsSec.sourceIntro")}
      effect={t.rich("settingsSec.sourceEffect", { link: <PageLink to="/">{t("common.workspace")}</PageLink> })}
    >
      <WithGeneral>{(d) => <SourceForm d={d} />}</WithGeneral>
    </SectionShell>
  );
}

// ------------------------------------------------------------------ albums › tags (the tag schema, DESIGN 18.16)

type SchemaLevel = "required" | "recommended" | "keep";

function SchemaList({ level, tags, album, move, toKeep, remove, add, toggleAlbum }: { level: SchemaLevel; tags: string[]; album: string[]; move: (tag: string) => void; toKeep?: (tag: string) => void; remove: (tag: string) => void; add: (tag: string) => void; toggleAlbum: (tag: string) => void }) {
  const t = useT();
  const [draft, setDraft] = useState("");
  const key = draft.trim().toUpperCase();
  const ok = key === "" || TAG_NAME.test(key);
  const submit = () => {
    if (key === "" || !ok) return;
    add(key);
    setDraft("");
  };
  const other = level === "required" ? "recommended" : level === "recommended" ? "required" : "recommended"; // where the arrow sends the tag
  const L = { required: ["settings.tagsRequired", "settings.tagsRequiredHelp", "settings.tagsAddRequired"], recommended: ["settings.tagsRecommended", "settings.tagsRecommendedHelp", "settings.tagsAddRecommended"], keep: ["settings.tagsKeep", "settings.tagsKeepHelp", "settings.tagsAddKeep"] }[level] as [MessageKey, MessageKey, MessageKey];
  return (
    <section className="space-y-2" data-testid={`schema-${level}`}>
      <div>
        <h3 className="text-sm font-semibold">{t(L[0])}</h3>
        <p className={hint}>{t(L[1])}</p>
      </div>
      {tags.length === 0 && <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("settings.tagsEmpty")}</p>}
      <ul className="space-y-1" data-testid={`schema-${level}-list`}>
        {tags.map((k) => (
          <li key={k} className="grid grid-cols-[minmax(0,1fr)_auto_repeat(3,1.75rem)] items-center gap-1" data-testid="schema-item" data-key={k}>
            <code className="min-w-0 wrap-anywhere rounded-control bg-zinc-100 px-2 py-1 text-sm dark:bg-zinc-800">{k}</code>
            {level !== "keep" && (
              <label className="flex items-center gap-1 text-xs text-zinc-600 dark:text-zinc-400" title={t("settings.albumWideHint")}>
                <input type="checkbox" checked={album.includes(k)} onChange={() => toggleAlbum(k)} data-testid="schema-album-toggle" aria-label={t("settings.albumWideToggle", { name: k })} />
                {t("settings.albumWide")}
              </label>
            )}
            <Button size="sm" variant="ghost" iconOnly className="col-start-3" icon={other === "required" ? ArrowUp : ArrowDown} label={t(other === "required" ? "settings.tagsMakeRequired" : "settings.tagsMakeRecommended", { name: k })} data-testid="schema-move" onClick={() => move(k)} />
            {toKeep && level !== "keep" && !album.includes(k) && (
              <Button size="sm" variant="ghost" iconOnly icon={Archive} label={t("settings.tagsMakeKeep", { name: k })} data-testid="schema-to-keep" onClick={() => toKeep(k)} />
            )}
            <Button size="sm" variant="ghost" iconOnly className="col-start-5" icon={X} label={t("settings.tagsRemove", { name: k })} data-testid="schema-remove" onClick={() => remove(k)} />
          </li>
        ))}
      </ul>
      <Field label={t(L[2])} error={ok ? undefined : t("settings.albumFieldInvalid")}>
        <div className="flex items-center gap-2">
          <input
            className="input min-w-0 w-56 font-mono"
            spellCheck={false}
            value={draft}
            data-testid={`schema-${level}-input`}
            aria-label={t(L[2])}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && submit()}
          />
          <Button icon={Plus} disabled={key === "" || !ok} data-testid={`schema-${level}-add`} onClick={submit}>
            {t("common.add")}
          </Button>
        </div>
      </Field>
    </section>
  );
}

function TagsForm({ d }: { d: GeneralSettings }) {
  const t = useT();
  const [schema, setSchema] = useState(d.tag_schema);
  const [newAlbum, setNewAlbum] = useState("");
  const savedSuffixes = (d.edition_suffixes ?? []).join("\n");
  const [suffixes, setSuffixes] = useState(savedSuffixes);
  const reset = () => { setSchema(d.tag_schema); setSuffixes(savedSuffixes); };
  useEffect(reset, [d]); // eslint-disable-line react-hooks/exhaustive-deps
  const managed = d.managed_tags;
  const place = (tag: string, level: SchemaLevel | null) =>
    setSchema((s) => {
      const required = s.required.filter((x) => x !== tag);
      const recommended = s.recommended.filter((x) => x !== tag);
      const keep = s.keep.filter((x) => x !== tag);
      if (level === "required") required.push(tag);
      if (level === "recommended") recommended.push(tag);
      if (level === "keep") keep.push(tag);
      // a tag that leaves the schema (or is only kept) is not album-wide any more (a managed one is still kept by the whitelist)
      const album = (level === null || level === "keep") && !managed.includes(tag) ? s.album.filter((x) => x !== tag) : s.album;
      return { required, recommended, album, keep };
    });
  /** album-wide on: the tag stays where it is, or joins «recommended» (so the whitelist never strips it) */
  const addAlbum = (tag: string) =>
    setSchema((s) => ({
      required: s.required,
      recommended: s.required.includes(tag) || s.recommended.includes(tag) || managed.includes(tag) ? s.recommended : [...s.recommended, tag],
      album: s.album.includes(tag) ? s.album : [...s.album, tag],
      keep: s.keep.filter((x) => x !== tag), // album-wide implies recommended: the higher level wins
    }));
  const toggleAlbum = (tag: string) => (schema.album.includes(tag) ? setSchema((s) => ({ ...s, album: s.album.filter((x) => x !== tag) })) : addAlbum(tag));
  const moveAlbum = (i: number, dir: -1 | 1) =>
    setSchema((s) => {
      const j = i + dir;
      if (j < 0 || j >= s.album.length) return s;
      const album = [...s.album];
      [album[i], album[j]] = [album[j] as string, album[i] as string];
      return { ...s, album };
    });
  const newKey = newAlbum.trim().toUpperCase();
  const newOk = newKey === "" || TAG_NAME.test(newKey);
  const submitAlbum = () => {
    if (newKey === "" || !newOk) return;
    addAlbum(newKey);
    setNewAlbum("");
  };
  const missingPublication = d.default_tag_schema.keep.filter(tag =>
    ![...schema.keep, ...schema.required, ...schema.recommended].includes(tag));
  const same = JSON.stringify(schema) === JSON.stringify(d.default_tag_schema);
  useGeneralForm({
    id: "general:tags",
    label: t("settingsNav.tags"),
    dirty: JSON.stringify(schema) !== JSON.stringify(d.tag_schema) || suffixes !== savedSuffixes,
    valid: true,
    body: () => ({ tag_schema: schema, edition_suffixes: suffixes.split("\n").map(v => v.trim()).filter(Boolean) }),
    reset,
  });
  return (
    <div className="card space-y-4 p-4" data-testid="tag-schema-settings">
      <SchemaList level="required" tags={schema.required} album={schema.album} move={(k) => place(k, "recommended")} toKeep={(k) => place(k, "keep")} remove={(k) => place(k, null)} add={(k) => place(k, "required")} toggleAlbum={toggleAlbum} />
      <SchemaList level="recommended" tags={schema.recommended} album={schema.album} move={(k) => place(k, "required")} toKeep={(k) => place(k, "keep")} remove={(k) => place(k, null)} add={(k) => place(k, "recommended")} toggleAlbum={toggleAlbum} />
      {!!missingPublication.length && <details>
        <summary className="cursor-pointer text-sm">{t("settings.publicationKeep")}</summary>
        <p className={hint}>{missingPublication.join(", ")}</p>
        <Button size="sm" data-testid="keep-publication" onClick={() =>
          setSchema(s => ({ ...s, keep: [...s.keep, ...missingPublication] }))}>{t("settings.addPublication")}</Button>
      </details>}
      {d.keep_groups && <details data-testid="keep-groups">
        <summary className="cursor-pointer text-sm">{t("keep.groups")}</summary>
        <p className={hint}>{t("keep.explain")}</p>
        {(["publication", "recording", "stores", "artistic", "technical", "rights", "description"] as const).map(group => {
          const fields = d.keep_groups![group];
          const missing = fields.filter(tag => ![...schema.keep, ...schema.required, ...schema.recommended].includes(tag));
          return <div key={group} className="my-2 flex flex-wrap items-center gap-2 border-t pt-2">
            <div className="min-w-0 flex-1 basis-64">
              <strong className="text-sm">{t(`keep.${group}` as const)}</strong>
              <span className="ml-2 text-sm">{fields.length - missing.length}/{fields.length}</span>
              {(["publication", "recording", "stores"] as string[]).includes(group) && missing.length > 0 &&
                <p className={hint}>{t("keep.risk")}</p>}
              <details className={hint}>
                <summary className="cursor-pointer">{t("keep.customize")}</summary>
                <div className="flex flex-wrap gap-3 py-2">
                  {fields.map(tag => <label key={tag} className="flex items-center gap-1">
                    <input type="checkbox" checked={!missing.includes(tag)}
                      disabled={schema.required.includes(tag) || schema.recommended.includes(tag)}
                      onChange={event => place(tag, event.target.checked ? "keep" : null)} />
                    {tag}
                  </label>)}
                </div>
              </details>
            </div>
            <Button size="sm" data-testid={`keep-group-${group}`} disabled={!missing.length}
              onClick={() => setSchema(s => ({ ...s, keep: [...s.keep, ...missing] }))}>
              {missing.length ? t("keep.add", { n: missing.length }) : t("keep.included")}
            </Button>
          </div>;
        })}
      </details>}
      <SchemaList level="keep" tags={schema.keep} album={schema.album} move={(k) => place(k, "recommended")} remove={(k) => place(k, null)} add={(k) => place(k, "keep")} toggleAlbum={toggleAlbum} />
      <section className="space-y-2" data-testid="album-fields-settings">
        <div>
          <h3 className="text-sm font-semibold">{t("settings.albumWideTitle")}</h3>
          <p className={hint}>{t("settings.albumWideHelp")}</p>
        </div>
        {schema.album.length === 0 && <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("settings.albumFieldsEmpty")}</p>}
        <ol className="space-y-1" data-testid="album-field-list">
          {schema.album.map((k, i) => (
            <li key={k} className="flex items-center gap-1" data-testid="album-field-item" data-key={k}>
              <code className="min-w-0 flex-1 wrap-anywhere rounded-control bg-zinc-100 px-2 py-1 text-sm dark:bg-zinc-800">{k}</code>
              <Button size="sm" variant="ghost" iconOnly icon={ArrowUp} label={t("settings.albumFieldUp", { name: k })} disabled={i === 0} onClick={() => moveAlbum(i, -1)} />
              <Button size="sm" variant="ghost" iconOnly icon={ArrowDown} label={t("settings.albumFieldDown", { name: k })} disabled={i === schema.album.length - 1} onClick={() => moveAlbum(i, 1)} />
              <Button size="sm" variant="ghost" iconOnly icon={X} label={t("settings.albumFieldRemove", { name: k })} data-testid="album-field-remove" onClick={() => toggleAlbum(k)} />
            </li>
          ))}
        </ol>
        <Field label={t("settings.albumWideAdd")} error={newOk ? undefined : t("settings.albumFieldInvalid")}>
          <div className="flex items-center gap-2">
            <input
              className="input min-w-0 w-56 font-mono"
              spellCheck={false}
              placeholder={t("settings.albumFieldAdd")}
              value={newAlbum}
              data-testid="album-field-input"
              aria-label={t("settings.albumWideAdd")}
              onChange={(e) => setNewAlbum(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && submitAlbum()}
            />
            <Button icon={Plus} disabled={newKey === "" || !newOk} data-testid="album-field-add" onClick={submitAlbum}>
              {t("common.add")}
            </Button>
          </div>
        </Field>
      </section>
      <Field label={t("settings.editionSuffixes")} hint={t("settings.editionSuffixesHint")}>
        <textarea className="input w-full" rows={3} value={suffixes} aria-label={t("settings.editionSuffixes")}
          data-testid="edition-suffixes" onChange={e => setSuffixes(e.target.value)} />
      </Field>
      <ManagedTags tags={d.managed_tags} testId="schema-managed" />
      <div>
        <ResetButton onClick={() => setSchema(d.default_tag_schema)} disabled={same} testId="schema-defaults" />
      </div>
    </div>
  );
}

export function TagsSection() {
  const t = useT();
  return (
    <SectionShell testId="section-tags" scope="shared" title={t("settingsNav.tags")} intro={t("settingsSec.tagsIntro")} effect={t("settingsSec.tagsEffect")}>
      <WithGeneral>{(d) => <TagsForm d={d} />}</WithGeneral>
    </SectionShell>
  );
}

// ------------------------------------------------------------------ albums › tag formats (DESIGN 18.17)

const DATE_PRECISIONS: { value: DatePrecision; label: MessageKey; hint: MessageKey }[] = [
  { value: "year", label: "settings.datePrecision_year", hint: "settings.datePrecisionHint_year" },
  { value: "full", label: "settings.datePrecision_full", hint: "settings.datePrecisionHint_full" },
  { value: "keep", label: "settings.datePrecision_keep", hint: "settings.datePrecisionHint_keep" },
];

function FormatsForm({ d }: { d: GeneralSettings }) {
  const t = useT();
  const [precision, setPrecision] = useState<DatePrecision>(d.date_precision);
  const reset = () => setPrecision(d.date_precision);
  useEffect(reset, [d]); // eslint-disable-line react-hooks/exhaustive-deps
  useGeneralForm({
    id: "general:formats",
    label: t("settingsNav.formats"),
    dirty: precision !== d.date_precision,
    valid: true,
    body: () => ({ date_precision: precision }),
    reset,
  });
  return (
    <div className="card space-y-3 p-4" data-testid="formats-settings">
      <p className={hint}>{t("settings.formatsHelp")}</p>
      <Field label={t("settings.datePrecision")} hint={t((DATE_PRECISIONS.find((p) => p.value === precision) ?? DATE_PRECISIONS[0]!).hint)}>
        <div className="flex items-center gap-2">
          <select className="select w-auto" value={precision} onChange={(e) => setPrecision(e.target.value as DatePrecision)} data-testid="date-precision" aria-label={t("settings.datePrecision")}>
            {DATE_PRECISIONS.map((p) => (
              <option key={p.value} value={p.value}>
                {t(p.label)}
              </option>
            ))}
          </select>
          <ResetButton onClick={() => setPrecision(d.default_date_precision)} disabled={precision === d.default_date_precision} testId="date-precision-default" />
        </div>
      </Field>
    </div>
  );
}

export function FormatsSection() {
  const t = useT();
  return (
    <SectionShell
      testId="section-formats"
      title={t("settingsNav.formats")}
      intro={t("settingsSec.formatsIntro")}
      effect={t.rich("settingsSec.formatsEffect", { link: <PageLink to="/">{t("common.workspace")}</PageLink> })}
    >
      <WithGeneral>{(d) => <FormatsForm d={d} />}</WithGeneral>
    </SectionShell>
  );
}

// ------------------------------------------------------------------ albums › checks and analysis

function PerformanceForm({ d }: { d: GeneralSettings }) {
  const t = useT();
  const [limit, setLimit] = useState(String(d.max_encoders));
  const [retention, setRetention] = useState(String(d.review_retention_minutes));
  const minutes = wholeOf(retention);
  const retentionOk = minutes >= 15 && minutes <= 10080;
  const workers = wholeOf(limit);
  const limitOk = workers >= 1 && workers <= 32;
  const low = Math.min(32, Math.ceil(d.audio_cpus / 3));
  const high = Math.min(32, Math.ceil(d.audio_cpus / 2));
  const reset = () => {
    setLimit(String(d.max_encoders));
    setRetention(String(d.review_retention_minutes));
  };
  useEffect(reset, [d]);
  useGeneralForm({
    id: "general:performance",
    label: t("settingsNav.performance"),
    dirty: (!d.encoders_managed && workers !== d.max_encoders) || minutes !== d.review_retention_minutes,
    valid: limitOk && retentionOk,
    body: () => ({
      ...(!d.encoders_managed && workers !== d.max_encoders ? { max_encoders: workers } : {}),
      ...(minutes !== d.review_retention_minutes ? { review_retention_minutes: minutes } : {}),
    }),
    reset,
  });
  return (
    <div className="space-y-4">
      <div className="card space-y-2 p-4">
        <h3 className="text-base font-semibold">{t("settings.audioTitle")}</h3>
        <Field label={t("settings.audioLimit")} error={limitOk ? undefined : t("settings.audioInvalid")}
          hint={t("settings.audioHint", { n: d.audio_cpus, range: low === high ? String(low) : `${low}–${high}` })} action={!d.encoders_managed && <ResetButton onClick={() => setLimit("2")} disabled={workers === 2} testId="max-encoders-default" />}>
          <input className="input w-28 tabular-nums" inputMode="numeric" data-testid="max-encoders"
            aria-label={t("settings.audioLimit")} disabled={d.encoders_managed}
            value={d.encoders_managed ? d.active_encoders : limit} onChange={(e) => setLimit(e.target.value)} />
        </Field>
        <p className={hint}>{t(d.encoders_managed ? "settings.audioManaged" : "settings.audioRestart", { n: d.active_encoders })}</p>
      </div>
      <div className="card space-y-2 p-4">
        <h3 className="text-base font-semibold">{t("reviews.title")}</h3>
        <Field label={t("settings.reviewRetention")} error={retentionOk ? undefined : t("settings.reviewRange")}
          hint={t("settings.reviewHint")} action={<ResetButton onClick={() => setRetention("1440")}
            disabled={minutes === 1440} testId="review-retention-default" />}>
          <input className="input w-28 tabular-nums" inputMode="numeric" data-testid="review-retention"
            aria-label={t("settings.reviewRetention")} value={retention} onChange={(e) => setRetention(e.target.value)} />
        </Field>
        <p className={hint}>{t("settings.reviewEffect")}</p>
      </div>
    </div>
  );
}

export function PerformanceSection() {
  const t = useT();
  return <SectionShell testId="section-performance" scope="shared" title={t("settingsNav.performance")}
    intro={t("settingsSec.performanceIntro")} effect={t("settingsSec.performanceEffect")}>
    <WithGeneral>{(d) => <PerformanceForm d={d} />}</WithGeneral>
  </SectionShell>;
}

function ChecksForm({ d }: { d: GeneralSettings }) {
  const t = useT();
  const cover = useOptionalNumber(d.cover_min_side, d.default_cover_min_side, 10000, d.last_cover_min_side);
  const [auto, setAuto] = useState(d.auto_analyze);
  useEffect(() => setAuto(d.auto_analyze), [d.auto_analyze]);
  const reset = () => {
    cover.reset();
    setAuto(d.auto_analyze);
  };
  useGeneralForm({
    id: "general:checks",
    label: t("settingsNav.checks"),
    dirty: auto !== d.auto_analyze || cover.dirty,
    valid: cover.valid,
    body: () => ({ cover_min_side: cover.value, auto_analyze: auto }),
    reset,
  });
  return (
    <div className="space-y-4">
      <div className="card space-y-2 p-4">
        <h3 className="text-base font-semibold">{t("settingsSec.coversTitle")}</h3>
        <CheckThreshold control={cover} id="cover-min-side" title={t("settings.warnSmallCover")}
          label={t("settings.coverMinSide")} defaultValue={d.default_cover_min_side}
          hint={t("settings.coverMinSideHint", { n: d.default_cover_min_side })} error={t("settings.coverMinSideInvalid")} />
      </div>
      <div className="card space-y-2 p-4">
        <h3 className="text-base font-semibold">{t("common.analysis")}</h3>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} data-testid="auto-analyze" />
          {t("settings.analyseAutomaticallyAfter")}
        </label>
        <p className={hint}>
          {t("settings.spectralAnalysisCutoff")} {t("settings.levelsHelp")}
        </p>
      </div>
    </div>
  );
}

export function ChecksSection() {
  const t = useT();
  return (
    <SectionShell
      testId="section-checks" scope="shared" related={{ group: "system", section: "performance" }}
      title={t("settingsNav.checks")}
      intro={t("settingsSec.checksIntro")}
      effect={t.rich("settingsSec.checksEffect", { link: <PageLink to="/">{t("common.workspace")}</PageLink> })}
    >
      <WithGeneral>{(d) => <ChecksForm d={d} />}</WithGeneral>
    </SectionShell>
  );
}

// ------------------------------------------------------------------ albums › online services

function CredentialField({ origin, label, help, testId, draft, change, children }: {
  origin: "env" | "setting" | "none";
  label: string;
  help: string;
  testId: string;
  draft: string | null;
  change: (value: string | null) => void;
  children?: ReactNode;
}) {
  const t = useT();
  // null marks removal for the save bar. An empty input leaves the stored value alone.
  const placeholder = t(origin === "none" ? "settings.tokenNotSet" : "settings.tokenSet");
  const state = draft === null ? t("settingsSec.tokenWillBeRemoved") : origin === "env" ? t("settings.tokenFromEnv") : placeholder;
  return (
    <Field label={label} hint={help}>
      <div className="flex flex-wrap items-center gap-2">
        <input
          className="input w-80 max-w-full font-mono"
          type="password"
          autoComplete="off"
          spellCheck={false}
          value={draft ?? ""}
          disabled={origin === "env" || draft === null}
          data-testid={testId}
          aria-label={label}
          placeholder={placeholder}
          onChange={(e) => change(e.target.value)}
        />
        <span className={hint} data-testid={`${testId}-state`}>{state}</span>
        {origin === "setting" && (draft === null ? (
          <Button icon={Undo2} onClick={() => change("")} data-testid={`${testId}-keep`}>{t("settingsSec.keepToken")}</Button>
        ) : (
          <Button onClick={() => change(null)} data-testid={`${testId}-clear`}>{t("common.remove")}</Button>
        ))}
        {children}
      </div>
    </Field>
  );
}

function OnlineForm({ d }: { d: GeneralSettings }) {
  const t = useT();
  const cfg = useQuery({ queryKey: ["app-config"], queryFn: api.appConfig });
  const [discogs, setDiscogs] = useState<string | null>("");
  const [fanart, setFanart] = useState<string | null>("");
  const [preference, setPreference] = useState(d.intl_preference);
  const [markets, setMarkets] = useState(d.edition_markets);
  const changedMarkets = JSON.stringify(markets) !== JSON.stringify(d.edition_markets);
  const [percent, setPercent] = useState(String(d.edition_duration_percent));
  const tolerance = Number(percent);
  const validPercent = percent.trim() !== "" && tolerance >= 0 && tolerance <= 100;
  const percentChanged = !validPercent || tolerance !== d.edition_duration_percent;
  const check = useMutation({ mutationFn: () => api.checkFanart(fanart?.trim() || undefined), gcTime: 0 });
  const reset = () => {
    setDiscogs("");
    setFanart("");
    setPreference(d.intl_preference);
    setMarkets(d.edition_markets);
    setPercent(String(d.edition_duration_percent));
    check.reset();
  };
  useEffect(reset, [d]); // eslint-disable-line react-hooks/exhaustive-deps
  const token = discogs === null ? "" : discogs.trim() || undefined;
  const key = fanart === null ? "" : fanart.trim() || undefined;
  const preferenceChanged = preference !== d.intl_preference;
  useGeneralForm({
    id: "general:online",
    label: t("settingsNav.online"),
    dirty: token !== undefined || key !== undefined || preferenceChanged || percentChanged || changedMarkets,
    valid: validPercent,
    body: () => ({ discogs_token: token, fanart_api_key: key, intl_preference: preferenceChanged ? preference : undefined,
      edition_markets: changedMarkets ? markets : undefined,
      edition_duration_percent: percentChanged ? tolerance : undefined }),
    reset,
  });
  return (
    <div className="space-y-4" data-testid="intl-settings">
      <div className="card space-y-3 p-4">
        <p className={hint}>{t("settings.intlTitlesHelp")}</p>
        <Field label={t("settings.intlPreference")} hint={t(`settings.intlPreference.${preference}.help`)}>
          <select className="select" value={preference} data-testid="intl-preference" onChange={(e) => setPreference(e.target.value as IntlPreference)}>
            <option value="automatic">{t("settings.intlPreference.automatic")}</option>
            <option value="prefer_official">{t("settings.intlPreference.prefer_official")}</option>
            <option value="prefer_transliteration">{t("settings.intlPreference.prefer_transliteration")}</option>
          </select>
        </Field>
        <p className={hint}>{t("settings.intlPreferenceExample")}</p>
        <Field label={t("settings.durationPercent")} hint={t("settings.durationPercentHint")}>
          <input type="number" className="input w-28" min={0} max={100} step="any" value={percent}
            data-testid="edition-duration-percent" aria-invalid={!validPercent} onChange={e => setPercent(e.target.value)} />
          {!validPercent && <p role="alert">{t("be.intl.duration_percent_invalid")}</p>}
        </Field>
        <CredentialField origin={d.discogs_token} label={t("settings.discogsToken")} testId="discogs-token"
          help={d.discogs_token === "env" ? t("settings.discogsTokenEnv") : t("settings.discogsTokenHint")}
          draft={discogs} change={setDiscogs} />
        <CredentialField origin={d.fanart_api_key} label={t("settings.fanartKey")} testId="fanart-key"
          help={d.fanart_api_key === "env" ? t("settings.fanartEnv") : t("settings.fanartHint")}
          draft={fanart} change={(v) => { setFanart(v); check.reset(); }}>
          <Button onClick={() => check.mutate()} data-testid="fanart-test"
            disabled={check.isPending || fanart === null || (!key && d.fanart_api_key === "none")}>
            {t(check.isPending ? "settings.testing" : "settings.test")}
          </Button>
          <span role="status" className={hint} data-testid="fanart-result">
            {check.isError ? t("fanart.unavailable") : check.data && t(`fanart.${check.data.status}`)}
          </span>
        </CredentialField>
      </div>
      {d.edition_countries && <MarketEditor settings={d} value={markets} change={setMarkets} />}
      <div className="card space-y-2 p-4" data-testid="online-status">
        <h3 className="text-base font-semibold">{t("settingsSec.otherServicesTitle")}</h3>
        <p className={hint}>{t("settingsSec.otherServicesHelp")}</p>
        <ul className="space-y-1 text-sm">
          <li data-testid="status-itunes">
            <SettingsLink group="system" section="experimental">{t("settingsSec.itunes")}</SettingsLink>
            <div>{t("settingsSec.itunesMetadata")} · {t(d.itunes_metadata ? "common.yes" : "common.no")}</div>
            <div>{t("settingsSec.itunesCovers")} · {t(d.itunes_covers ? "common.yes" : "common.no")}</div>
          </li>
          <li data-testid="status-lrclib">
            <span className="font-medium">{LRCLIB}</span> · {t("settingsSec.lrclibStatus")} <code>{cfg.data?.lrclib_url ?? "…"}</code>
          </li>
          <li data-testid="status-covers">
            <span className="font-medium">{t("settingsSec.coverSources")}</span> · {COVER_SOURCES} · {t("settingsSec.noKeyNeeded")}
          </li>
          <li data-testid="status-intl">
            <span className="font-medium">{t("settingsSec.intlSources")}</span> · {INTL_SOURCES} · {t("settingsSec.noKeyNeeded")}
          </li>
        </ul>
      </div>
    </div>
  );
}

export function OnlineSection() {
  const t = useT();
  return (
    <SectionShell
      testId="section-online" scope="external" related={{ group: "library", section: "lastfm" }}
      title={t("settingsNav.online")}
      intro={t("settingsSec.onlineIntro")}
      effect={t.rich("settingsSec.onlineEffect", { link: <PageLink to="/">{t("common.workspace")}</PageLink> })}
    >
      <WithGeneral>{(d) => <OnlineForm d={d} />}</WithGeneral>
    </SectionShell>
  );
}

// ------------------------------------------------------------------ export › history

function HistoryForm({ d }: { d: GeneralSettings }) {
  const t = useT();
  const duration = useOptionalNumber(d.history_retention_days, d.default_history_retention_days, 36500);
  const [confirmedDays, setConfirmedDays] = useState<number>();
  const confirmed = confirmedDays === duration.value;
  useEffect(() => setConfirmedDays(undefined), [duration.value, d.history_retention_days]);
  useGeneralForm({
    id: "general:history",
    label: t("settingsNav.history"),
    dirty: duration.dirty,
    valid: duration.valid && (!duration.shorter || confirmed),
    body: () => ({ history_retention_days: duration.value }),
    reset: duration.reset,
  });
  return (
    <div className="card space-y-3 p-4" data-testid="history-settings">
      <HistoryDuration control={duration} label={t("tools.keepHistoryFor")} defaultValue={d.default_history_retention_days} id="history-retention" />
      <p className={hint}>{t("tools.retentionHelp", { n: d.default_history_retention_days })}</p>
      {duration.shorter && <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-1" checked={confirmed} data-testid="confirm-history-expiry"
          onChange={e => setConfirmedDays(e.target.checked ? duration.value : undefined)} />
        {t("settings.confirmHistoryExpiry", { n: duration.value })}
      </label>}
      <Link to="/tools/history" className="link inline-flex items-center gap-1 text-sm" data-testid="history-link">
        {t("settingsSec.openHistory")} <ArrowRight size={14} aria-hidden />
      </Link>
    </div>
  );
}

export function HistorySection() {
  const t = useT();
  return (
    <SectionShell
      testId="section-history"
      title={t("settingsNav.history")}
      intro={t("settingsSec.historyIntro")}
      effect={t.rich("settingsSec.historyEffect", { link: <PageLink to="/export">{t("common.export")}</PageLink> })}
    >
      <WithGeneral>{(d) => <HistoryForm d={d} />}</WithGeneral>
    </SectionShell>
  );
}

// ------------------------------------------------------------------ export › file names (international titles format)

function IntlFormatForm({ d }: { d: GeneralSettings }) {
  const t = useT();
  const [intlFormat, setIntlFormat] = useState(d.intl_format);
  const reset = () => setIntlFormat(d.intl_format);
  useEffect(reset, [d]); // eslint-disable-line react-hooks/exhaustive-deps
  const ok = intlFormat.includes("{original}") && intlFormat.includes("{international}");
  useGeneralForm({
    id: "general:intl",
    label: t("settingsSec.intlFormatLabel"),
    dirty: ok && intlFormat !== d.intl_format,
    valid: ok,
    body: () => ({ intl_format: intlFormat }),
    reset,
  });
  return (
    <div className="card space-y-3 p-4" data-testid="intl-format-settings">
      <h2 className="text-lg font-semibold">{t("settings.intlTitles")}</h2>
      <p className={hint}>{t("settingsSec.intlFormatHelp")}</p>
      <Field label={t("settings.intlFormat")} hint={t("settings.intlFormatHint", { ...FMT_VARS, fmt: d.default_intl_format })} error={ok ? undefined : t("settings.intlFormatInvalid", FMT_VARS)}>
        <div className="flex items-center gap-2">
          <input className="input font-mono" value={intlFormat} spellCheck={false} data-testid="intl-format" aria-label={t("settings.intlFormat")} onChange={(e) => setIntlFormat(e.target.value)} />
          <ResetButton onClick={() => setIntlFormat(d.default_intl_format)} disabled={intlFormat === d.default_intl_format} />
        </div>
      </Field>
    </div>
  );
}

export function IntlFormatCard() {
  return <WithGeneral>{(d) => <IntlFormatForm d={d} />}</WithGeneral>;
}

// ------------------------------------------------------------------ cleanup › originals archive

function ArchiveForm({ d }: { d: GeneralSettings }) {
  const cfg = useQuery({ queryKey: ["app-config"], queryFn: api.appConfig, staleTime: 60_000 });
  const t = useT();
  const [archiveDir, setArchiveDir] = useState(d.archive_dir);
  const [rules, setRules] = useState<RuleDraft[]>(draftsOf(d.archive_rules));
  const [picking, setPicking] = useState(false);
  const reset = () => {
    setArchiveDir(d.archive_dir);
    setRules(draftsOf(d.archive_rules));
  };
  useEffect(reset, [d]); // eslint-disable-line react-hooks/exhaustive-deps
  const rulesOk = rules.every((r) => r.source.trim() !== "" && r.destination.trim() !== "");
  const rulesDirty = JSON.stringify(rules) !== JSON.stringify(draftsOf(d.archive_rules));
  useGeneralForm({
    id: "general:archive",
    label: t("settings.archiveOfOriginals"),
    dirty: archiveDir.trim() !== d.archive_dir || rulesDirty,
    valid: rulesOk,
    body: () => ({
      archive_dir: archiveDir.trim(),
      archive_rules: rulesDirty && rulesOk ? rules.map((r) => ({ ...r, source: r.source.trim(), destination: r.destination.trim() })) : undefined,
    }),
    reset,
  });
  const start = archiveDir || (d.archive_roots.length === 1 ? (d.archive_roots[0]?.path ?? "") : "");
  return (
    <div className="card space-y-3 p-4" data-testid="archive-settings">
      <p className={hint}>{t("settings.archiveOriginalsClean")}</p>
      {d.archive_roots.length === 0 ? (
        <Alert tone="info" data-testid="archive-no-roots">
          {cfg.data?.local ? t("local.archive") : t.rich("settings.noArchiveRoots", { mount: <code>{"- /mnt/user/Music/Originali:/archive"}</code>, env: <code>{"FLACFLOW_ARCHIVE_ROOTS"}</code> })}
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
            <div className="flex flex-wrap gap-2 sm:flex-nowrap">
              <input className="input min-w-0 font-mono" spellCheck={false} value={archiveDir} data-testid="archive-dir" aria-label={t("settings.archiveFolder")} placeholder={t("settings.notConfigured")} onChange={(e) => setArchiveDir(e.target.value)} />
              <Button className="whitespace-nowrap" icon={Folder} data-testid="pick-archive" onClick={() => setPicking(true)}>
                {t("common.browse")}
              </Button>
              <Button onClick={() => setArchiveDir("")} disabled={archiveDir === ""} data-testid="archive-clear">
                {t("common.remove")}
              </Button>
            </div>
          </Field>
          <ArchiveRulesEditor rules={rules} stored={d.archive_rules} onChange={setRules} defaultDestination={start} />
          {!rulesOk && <p className="text-xs text-red-700 dark:text-red-400" data-testid="archive-rules-incomplete">{t("settings.archiveRuleIncomplete")}</p>}
        </>
      )}
      <ExportFolderPicker
        open={picking}
        kind="archive"
        initial={start}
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

export function ArchiveSection() {
  const t = useT();
  return (
    <SectionShell
      testId="section-archive"
      title={t("settingsNav.archive")}
      intro={t("settingsSec.archiveIntro")}
      effect={t.rich("settingsSec.archiveEffect", { link: <PageLink to="/cleanup">{t("settingsSec.archiveEffectLink")}</PageLink> })}
    >
      <WithGeneral>{(d) => <ArchiveForm d={d} />}</WithGeneral>
    </SectionShell>
  );
}

// ------------------------------------------------------------------ automation › new purchases

function PurchasesForm({ d }: { d: GeneralSettings }) {
  const t = useT();
  const interval = useOptionalNumber(d.purchases_interval_min, d.default_purchases_interval_min, 1440, d.last_purchases_interval_min);
  useGeneralForm({
    id: "general:purchases",
    label: t("common.newPurchases"),
    dirty: interval.dirty,
    valid: interval.valid,
    body: () => ({ purchases_interval_min: interval.value }),
    reset: interval.reset,
  });
  return (
    <div className="card space-y-3 p-4" data-testid="purchases-settings">
      <p className={hint}>{t("settings.flacflowLooksNow")}</p>
      <CheckThreshold control={interval} id="purchases-interval" title={t("settings.autoPurchases")}
        label={t("settings.checkEveryMinutes")} defaultValue={d.default_purchases_interval_min}
        hint={t("settings.purchasesIntervalHint", { n: d.default_purchases_interval_min })} error={t("settings.enterAWhole")} />
    </div>
  );
}

export function PurchasesSection() {
  const t = useT();
  return (
    <SectionShell
      testId="section-purchases"
      title={t("common.newPurchases")}
      intro={t("settingsSec.purchasesIntro")}
      effect={t.rich("settingsSec.purchasesEffect", { link: <PageLink to="/">{t("common.workspace")}</PageLink> })}
    >
      <WithGeneral>{(d) => <PurchasesForm d={d} />}</WithGeneral>
    </SectionShell>
  );
}
