# UX/UI review, 2026-12-06

Source: Opus review (screenshots in `/private/tmp/claude-501/ux-review/shots/`, which may no longer be available). Approved by the user in full, with the decisions listed in §0. Paths are relative to `frontend/src/`. The app UI is in Italian, so UI labels are quoted in Italian, with an English gloss in parentheses on first use.

## 0. User decisions

- Fix all high and medium priority findings, plus the low priority ones that are cheap.
- Icons: lucide-react, replacing emoji and Unicode glyphs.
- Grid side panel: collapsible, with the state remembered.
- Export history: moved to the Export page as a "Storico" (History) view, with a link left in Settings.

## 1. Base design system (to apply everywhere)

Buttons (`index.css`, `@layer components`):

| Class | Use |
|---|---|
| `.btn` | Neutral secondary |
| `.btn-primary` | At most one per area: it is the next action of the flow |
| `.btn-danger` | Filled, only for the confirmation inside a dialog |
| `.btn-danger-ghost` | Red border and text on a neutral background; opens a confirmation |
| `.btn-ghost` | Row actions and icon-only buttons |

- Size `.btn-sm` (`px-2 py-0.5 text-xs`), which replaces the `!px-2 !py-0.5` overrides.
- Labels use the verb + object form. An ellipsis "…" means a dialog or a preview opens.

Badges: a `<Badge tone>` component. The base tone is neutral, never amber.

| Tone | Colors | Meaning |
|---|---|---|
| neutral | zinc | Information: format, "exists", "manual", "inconclusive", counters at 0 |
| ok | green | Intact, verified, consistent Hi-Res or CD, "Equivalente" (equivalent), export succeeded, already exported (with icon) |
| warn | amber | Non-blocking warnings: missing tags, spectral suspicions, "modified after export", metadata differences |
| error | red | Blocking problems: corrupt, failed verification, audio differences |
| info | sky | Suggestions and jobs in progress |
| accent | indigo | Overlay changes ("N modificate", N modified) |

Remove all the scattered `!bg-…` overrides. When a counter is 0 the badge uses the neutral tone, or is not shown.

Modal dialogs: a single `<Dialog title subtitle size footer>` component, based on the native `<dialog>`.
- Widths: `sm` = `max-w-md`, `md` = `max-w-xl`, `lg` = `max-w-4xl`, `full`.
- Header with the title. For confirmations the title is a question, e.g. "Eliminare «X»?" (Delete "X"?).
- Scrollable body.
- Right-aligned footer: the secondary button first, then the primary one, which sits on the right.
- Destructive actions: explicit verb ("Elimina 20 file", Delete 20 files), `.btn-danger`, initial focus on the secondary button.
- Esc closes the dialog, except while an operation is running.
- Label of the exit button: "Chiudi" (Close) for consultation dialogs, "Annulla" (Cancel) for those that ask for a choice.
- The component replaces `ConfirmDialog`, `Modal` (AlbumDialogs), `PipelineDialog`, `BulkDialog`, `CleanupDialog`, `ExportFolderPicker`, `SpectrogramDialog` and `FolderImages` (CoverPanel).

Fields:
- `.input` / `.select`: `rounded-md border-zinc-300 px-2 py-1 text-sm dark:bg-zinc-950`, plus the `.input-sm` variant. Remove the duplicated `inputCls` (`SelectField.tsx`, `BulkDialog.tsx`, `SettingsPage.tsx`).
- Labels with `Field` from `SelectField.tsx` (`text-xs font-medium text-zinc-700`). Upper case with letter spacing is used only for section headings.

Other components to extract:
- `PageHeader`: title equal to the menu item, a one-line subtitle on the page's role in the flow, actions, breadcrumb.
- `Section`: with a step number, reusing the one in ComparePage.
- `Segmented` and `Tabs`: accessible, with keyboard arrows. A single color for the active state. Sub-tabs use the underline style.
- `Progress`: unifies `JobProgress`, the `Bar` of ExportPage and the Compare progress.
- `Alert`: info, warn, error tones.
- `EmptyState` and `Spinner`.
- `.link`: `text-indigo-700 hover:underline dark:text-indigo-300`.

Spacing and typography:
- Spacing on the scale 1, 2, 3, 4, 6. Cards `p-4`, sections `space-y-4`, toolbars `gap-2`, grid rows 32 px.
- h1: `text-xl font-semibold`.
- h2: `text-base font-semibold`.
- Section headings: `text-xs uppercase tracking-wide text-zinc-500`.
- Body: `text-sm`.
- Secondary text: `text-xs text-zinc-500`.
- Monospaced font only for paths, file names and tag keys.

Focus: on `.btn`, `.input`, `.link`, menu items and tabs, `focus-visible:outline-2 outline-offset-2 outline-indigo-500`.

## 2. Italian glossary

The Italian terms are the canonical UI copy. The first column says what the term is for.

| Concept | Term (Italian UI) | Avoid |
|---|---|---|
| undo | Annulla modifica (⌘Z), with icon and tooltip | Annulla alone in ambiguous contexts |
| redo | Ripeti (⇧⌘Z) | Ripristina |
| closing a dialog without acting | Annulla (choice dialogs) / Chiudi (consultation dialogs) | — |
| stopping a running job | Interrompi | Annulla |
| removing tags, values or covers | Rimuovi | Cancella |
| files on disk and configuration entities | Elimina, always with confirmation | — |
| history | Svuota storico (everything) / Dimentica (one run) | — |
| closing the workspace with unexported changes | Scarta le modifiche | — |
| Compare session | Scarta | — |
| discarding the overlay changes | Torna all'originale | Ripristina originale |
| reset | Valori predefiniti | Ripristina predefiniti |
| pipeline | Esegui pipeline… → preview dialog → Applica | — |
| long jobs | Avvia verifica integrità / Avvia analisi | — |
| export | Calcola anteprima → Avvia export → Pulisci workspace… | — |
| cleanup | Rimuovi dal workspace / Elimina sorgenti e rimuovi | — |
| states | Integro / Corrotto / Non verificabile; Sospetto (analysis); Avviso / Errore bloccante | — |
| findings by consequence (phase 22a) | Bloccato (red) / Da decidere (amber) / Note (neutral, never counted); Pronto per l'export (green); Pipeline da eseguire | Avvisi / «N avvisi non bloccanti» as a count |
| album status | Stato; Dettagli (closed disclosure) | Warnings column |
| provider the pipeline uses | «OTOTOY (suggerito)»; Assegna provider… | Accetta i suggerimenti |
| export preview | Anteprima e avvio; Ricalcola (secondary); Vai all'export (N pronti); Esporta N pronti | Calcola anteprima as a required step |
| new purchases | Nuovi acquisti; Apri; Sfoglia la sorgente | — |
| the phone destination (Opus, AAC or ALAC) | Telefono, the codec as a suffix: Telefono (Opus), Telefono (ALAC) | Opus/AAC/ALAC, "Opus (telefono)" |
| blocked albums in the export preview (phase 22) | «1 album bloccato» / «1 blocked album»; Escludi album / Exclude album; Esporta senza gli album bloccati / Export without blocked albums | Per-destination error counts |
| run with a failed media server or script (phase 22) | Completato con N avvisi / Completed with N warnings; the rows under «Dopo l'export» / «After the export» | Separate cards per outcome |
| a required tag that is missing | Tag mancante: X / Missing tag: X (one finding, any source) | «N. traccia mancante» / «Missing track no.» |

In English: Annulla modifica = undo edit; Ripeti = redo; Interrompi = stop; Rimuovi = remove; Elimina = delete; Svuota storico = clear history; Dimentica = forget; Scarta le modifiche = discard changes; Torna all'originale = back to original; Valori predefiniti = default values; Avvia verifica integrità = start integrity check; Avvia analisi = start analysis; Calcola anteprima = compute preview; Avvia export = start export; Pulisci workspace = clean up workspace; Integro = intact; Corrotto = corrupt; Non verificabile = not verifiable; Sospetto = suspect; Avviso = warning; Errore bloccante = blocking error.

Other terms:
- "Workspace" stays as a technical term, with the subtitle "Area di lavoro: Acquisti · 6 album" (Work area: Acquisti · 6 albums).
- "Copertina" (cover), not "Cover".
- "Upsampling?" and "Possibile lossy" (possibly lossy).
- Plurals with a helper `plural(n, "traccia", "tracce")` (track, tracks).
- Dates with the year.
- flac messages in Italian, with the technical text in a tooltip or inside `<details>`.
- No native control in English: no "Choose File".

## 2b. English glossary

The English UI (DESIGN 15) follows the same concepts as the Italian glossary above. Keep English concise: the layouts were tuned for Italian.

| Concept | Term (English UI) | Avoid |
|---|---|---|
| undo / redo | Undo (⌘Z) / Redo (⇧⌘Z) | Revert |
| closing a dialog without acting | Cancel (choice dialogs) / Close (consultation dialogs) | - |
| stopping a running job | Stop | Cancel, Abort |
| removing tags, values or covers | Remove | Delete |
| files on disk and configuration entities | Delete, always with confirmation | Remove |
| history | Clear history (everything) / Forget (one run) | - |
| closing the workspace with unexported changes | Discard changes | - |
| Compare session | Discard session | - |
| discarding the overlay changes | Revert to original | Restore original |
| reset | Defaults | Reset to defaults |
| features | Apply structure, Folder check, Compare, Reduced FLAC, Destination check, Automatic mode, Cleanup, Archive originals, Delete sources and remove, New purchases | - |
| states | Intact / Corrupt / Not verifiable; Suspect (analysis); Warning / Blocking error | - |
| findings by consequence (phase 22a) | Blocked (red) / To decide (amber) / Notes (neutral, never counted); Ready to export (green); Pipeline not run | Warnings / "N non-blocking warnings" as a count |
| album status | Status; Details (closed disclosure) | Warnings column |
| provider the pipeline uses | "OTOTOY (suggested)"; Assign provider... | Accept the suggestions |
| export preview | Preview and start; Recalculate (secondary); Go to export (N ready); Export N ready | Compute preview as a required step |
| new purchases | New purchases; Open; Browse source | - |
| long jobs | Start integrity check / Start analysis | - |
| the phone destination (Opus, AAC or ALAC) | Phone, the codec as a suffix: Phone (Opus), Phone (ALAC) | Opus/AAC/ALAC, "Opus (phone)" |
| export | Compute preview, Start export, Clean up workspace... | - |

Conventions: sentence case for labels, curly quotes around quoted names, "Workspace" stays untranslated, plurals with `Intl.PluralRules` ("1 track", "3 tracks"), decimal separators and dates through `Intl` following the active language.

## 3. Findings

### A. Flow and intent
- F1 (high) The export plan errors must be grouped by cause and by album, e.g. "Night Signals: 6 tracce senza TRACKNUMBER" (6 tracks without TRACKNUMBER), with the probable cause ("nessun provider / pipeline non eseguita", no provider / pipeline not run) and the actions "Apri album" (Open album), "Esegui pipeline…", "Forza…" (Force…). File: `pages/ExportPage.tsx` ~128-137, ~580-590.
- F2 (high) The Export album list needs the same badges as the Workspace list (integrity, analysis, provider or "nessun provider", already exported). Above the list, a summary such as "2 album senza provider · 1 traccia corrotta" (2 albums without provider · 1 corrupt track). The "⚠ 30" badge must be replaced with something understandable. File: ExportPage ~494-509.
- F3 (high)
  - Phase indicator in the header: "1 Workspace → 2 Export → 3 Pulizia" (1 Workspace → 2 Export → 3 Cleanup), with counts. Superseded: the stepper is gone and its information lives in the main nav (see "Navigation patterns" below).
  - A "Vai all'export →" (Go to export →) button in the album list toolbar.
  - In the final report, an action bar at the top: "Pulisci workspace…" as the primary action, "Confronta con i riferimenti" (Compare with references) and "Nuovo export" (New export) as secondary ones.
  - Export is split into numbered sections: 1 Profilo e album (Profile and albums), 2 Anteprima (Preview), 3 Esecuzione (Execution), 4 Pulizia (Cleanup).
- F4 (high) Order in the plan: blocking errors first, then conflicts, then warnings. The FLAC/MP3 split of the same album is merged into one block with "FLAC · MP3" chips. The warnings block is collapsible (`<details>`) when there are more than 2 warnings.
- F5 (medium) The export history moves to the Export page, per the user's decision.
- F6 (medium) ⌘Z/⇧⌘Z work only on the Workspace and Album routes. Every undo shows a toast "Annullato: <etichetta>" (Undone: <label>). In Export, an undo invalidates the plan. File: `hooks/useHistory.ts`, `components/Layout.tsx`.
- F7 (medium) A cover "from folder" and an "embedded" cover must be told apart in the album list, with the warning "Copertina solo nella cartella" (Cover only in the folder).
- F8 (medium) "N modificate dopo l'export" (N modified after export) is shown only if the overlay changed after the export; otherwise the information merges into the "esportato" (exported) badge.

### B. Visual consistency
- V1 (high) Badge tones as in the §1 table. The same verdict must have the same color everywhere (AnalysisBadge and SpectrogramDialog). Compare cards with a count of 0 use the neutral tone.
- V2 (high) A single `<Dialog>`, see §1.
- V3 (medium) `.input` and `.select` unified.
- V4 (medium) A single style for labels (`Field`).
- V5 (medium) `Segmented` and `Tabs` unified, with sub-tabs in the underline style.
- V6 (medium) A consistent `PageHeader`. The Compare page title must equal the menu item. Breadcrumb "Workspace / Acquisti / Night Signals".
- V7 (low) lucide-react icons instead of emoji and glyphs, with `aria-hidden` plus text or `aria-label`.
- V8 (low) A `.link` class with a dark-theme variant. File: `ExportPage.tsx` ~477, 486, 489, 838; `CoverPanel.tsx` ~81, 191; `MultiValueEditor.tsx` ~56.

### C. Terminology
- T1-T5: apply the §2 glossary everywhere, including menus, toasts, reports, README and help texts. Known cases:
  - `UndoRedo.tsx` (Annulla/Ripristina);
  - `TrackGrid.tsx`: "Cancella tag", "Ripristina originale", toast "Copiati 1 valori" (Copied 1 values);
  - `IntegrityBar.tsx` (Annulla → Interrompi);
  - `ExportPage.tsx` ~693 (Annulla export → "Interrompi export…" with confirmation), ~558 "1 tracce (anomala)" (1 tracks, anomalous);
  - `ComparePage`;
  - `SelectionPanel.tsx` ~118;
  - `lib.ts` ~59-64 (verdicts in English);
  - the "Cover" column (`TrackWorkbench.tsx` ~27, `TrackGrid.tsx` ~315);
  - `SettingsFile.tsx` ~142 (native file control);
  - dates without the year.
- T6: add the Workspace subtitle.

### D. Feedback and states
- S1 (medium) A single `Progress`. Long jobs (integrity, analysis, export, compare) appear in a fixed status bar below the global header, visible from every page, with "Interrompi". The "in corso" (in progress) badge uses the info tone and does not shift the grid.
- S2 (medium) Export completed successfully:
  - green bars and ✓ in the title;
  - zero counters hidden;
  - the Album section is collapsible, closed by default at the end.
- S3 (medium) Errors:
  - inline with `Alert` for validation errors or errors of a section;
  - toasts for out-of-context actions;
  - a default `onError` for all mutations, through `QueryClient.defaultOptions`.
  - Known cases: `assign` and `close` in WorkspacePage, RuleCard.
- S4 (medium) Settings:
  - a sticky bar "Modifiche non salvate · Annulla modifiche · Salva" (Unsaved changes · Undo changes · Save) for long forms;
  - a warning when switching tab with pending changes;
  - a short-lived "Salvato" (Saved) indication for fields that save themselves.
- S5 (low)
  - "Aggiungi tutta questa cartella" (Add this whole folder) must be disabled if the folder contains no audio.
  - When the outcome is problematic, the toast uses the warn tone.
  - The toast position must not cover the side panel.
- S6 (low) Consistent `EmptyState` and `Spinner`.

### E. Destructive actions
- D1 (high) "Elimina regola" (Delete rule) must ask for confirmation (`RuleCard.tsx` ~86-88).
- D2 (medium) Bulk removals:
  - trash icon gray, red on hover;
  - after every mass change (side panel, column menu, Del/Backspace on the grid, "Rimuovi tutte" (Remove all) covers), a toast "TAG rimosso da N tracce · Annulla modifica" (TAG removed from N tracks · Undo edit), as for paste.
- D3 (medium) Buttons that open a delete confirmation use `.btn-danger-ghost`, or sit in a "⋯" menu: Elimina provider e profili, Dimentica tutto, Elimina regola. File: `SettingsPage`, `ExportSettings.tsx` ~194, ~445, `HistoryPanel.tsx` ~87.
- D4 (medium) "Interrompi export…" with a confirmation that explains what remains on disk.
- D5 (low) In `CleanupDialog`, when the "delete" option is selected, border and background turn red.
- D6 (low) Covers:
  - a single checkbox "Ambito: tutto l'album" (Scope: whole album) instead of the duplicated link;
  - uniform small buttons;
  - removal buttons in the danger-ghost style.

### F. Density and grid
- G1 (high) Grid:
  - the selection column and the first identity column (Album or File) sticky on the left;
  - the group header label sticky on the left, so it does not become an empty band when scrolling horizontally.
- G2 (high) Side panel:
  - collapsible, with a toggle and persistent state;
  - at 1280 px the grid uses the full width and the panel opens as an overlaid drawer;
  - short headers with minimum widths: "Disco", "N.", an icon for the cover.
- G3 (medium) Toolbar split into three fixed zones:
  - left: filters, with grouping in a "Vista ▾" (View) menu;
  - center: the selection counter and "Deseleziona" (Deselect);
  - right: Azioni ▾ (Actions), Colonne ▾ (Columns), "Controlli ▾" (Checks: verification and analysis) and the primary "Esegui pipeline…".
  - Annulla/Ripeti appear only once, in the page header.
- G4 (medium) The album page warnings become a collapsible row of chips ("5 avvisi ▸", 5 warnings).
- G5 (medium) The Stato (Status) column of the album list:
  - compact, separate columns: Integrità, Analisi, Avvisi (counter with popover), Export (icon and date);
  - alternatively, a pill with the worst problem and a popover with the details.
- G6 (medium) Feature discovery:
  - a shortcuts sheet, opened with `?` or with a button;
  - shortcuts shown in the menus (`hint` prop);
  - "⋯" replaced by a list icon with the tooltip "Più valori" (More values);
  - double click on the Analisi cell to open the spectrogram;
  - shortcut legend at the top, not at the bottom of the page.
- G7 (low) Export plan rows: the path base appears once and the rows keep the relative path; technical messages go inside `<details>`.

### G. Accessibility
- A1 (medium) Focus styles, see §1.
- A2 (medium) Accessible tabs: `tablist`/`tab`/`tabpanel`, `aria-controls`, keyboard arrows. File: `WorkspacePage.tsx` ~310, `SettingsPage`.
- A3 (medium)
  - Minimum contrast `text-zinc-500` for informational text.
  - `aria-label` on icon-only buttons (e.g. `RuleCard.tsx` ~71, the provider "+").
  - Up/down arrow navigation in menus (`Popover`).
  - Integrity and analysis states must not rely on color alone.

## 4. To preserve

- Cleanup safety: typing the number of files, the MP3-only case, forced albums.
- The "always preview" principle: pipeline diffs, Bulk dialogs with live preview, rule and template tests.
- The step structure of the Compare page, to be taken as the model for Export.
- The power-user features of the grid.
- The honest explanatory texts about limits.
- The dark theme.
- The zinc palette with a single indigo accent.

## 5. Navigation patterns (nav badges and Tools menu)

- Main menu: Workspace · Tools ▾ · Settings (DESIGN 18.4). There is no Export item and no stepper in the header: Workspace is
  active on `/`, `/album/*` and `/export`, and the steps (Albums and tags → Export → Cleanup) are in the pages (`FlowSteps`).
- Nav badge: a small pill inside a nav item that carries live status, one only. Workspace shows the album count while a workspace
  is loaded and nothing is exported; "N da esportare" (N to export) when a run finished and some albums are still to export; an
  amber "Pulizia da fare" (Cleanup pending) when everything was exported and the cleanup is left; nothing without a workspace. Below `lg` the pill shows only the number (or a dot), from `lg` up the
  full label. The tooltip of the item keeps the detail. Badges are status, never actions.
- Tools menu: a dropdown (the shared `Popover` with `role="menu"`, arrow keys, Escape, click outside) listing each tool with an icon,
  its name and a one-line description, then "Tutti gli strumenti" (All tools). The Tools item is highlighted on any `/tools/*` route.
  The tool list lives in `components/toolsList.ts` and feeds both the dropdown and the index page cards.
- The export history is the fourth tool (Tools › Export history, `#/tools/history`).
- Tool pages: breadcrumb "Strumenti › <tool>", a title equal to the menu name and a one-line subtitle.
- Resizable grid columns: a 8 px handle on the right edge of every header (`role="separator"`, keyboard: arrows resize, Enter fits),
  widths saved in the grid layout (`widths`) and reset from the Columns menu.
