# UX review 2 (v1.5), 2026-12-08

Opus review of the whole flow after phases 15-21, run on a realistic sample library in Italian and English at 1440 and 1024 px (screenshots were kept outside the repository). This document is the specification for phase 22 (UX fixes). Section numbers are referenced from commits.

## Assessment

The foundations are solid: always a preview, a numbered Export page, honest copy, safe cleanup, good dark theme. The main path is no longer obvious: every screen offers a dense row of equally weighted controls above a wall of amber badges, most of which need no action, and the one that mattered got lost.

First purchase (OTOTOY, 1 album), empty app to cleaned workspace: 17 clicks, 3 typed fields and 6 unguided decisions (which "Open as workspace" button; whether to accept the provider suggestion before running the pipeline; what "1 warning" means; that ALBUMARTIST is not a grid column; that the missing tag must be typed into "Add tag"; why "Archive originals" is disabled at cleanup). Target: 7 clicks, no typed fields.

Biggest problems:
1. Warnings no longer mean anything. The default Comune pipeline does not fill ALBUMARTIST or DISCNUMBER but its own check_required demands them, so 10 of 11 albums are amber after the pipeline. The warning that mattered ("would be written to more than one folder", missing ALBUMARTIST plus a feat. artist) was folded into "4 non-blocking warnings" and the album was exported split into two folders.
2. The pipeline ignores the provider the app already recognised: the row shows "Suggested: OTOTOY" but "Run pipeline on all" runs with no provider, producing wrong totals one click from Apply.
3. Nothing tells the user what to do next (primary button stays "Run pipeline", preview and start are separate clicks, the cleanup step describes a button elsewhere, after cleanup the user lands on an empty page while the bell lists the next purchases).
4. The same status is rendered three ways with duplicates (true peak as badge and chip, lossy and upsampled as two badges, already in FLAC and MP3 as two badges).
5. At 1024 px the useful information is off-screen (album list scrolls, grid shows Integrity/Analysis before the tags, the side panel does not open on selection).

## P1: must fix

P1-1. Default pipeline leaves required tags missing. Extend `compute_totals` (no new rule): single disc → DISCNUMBER=1 and DISCTOTAL=1; disc derived from the folder → DISCNUMBER; ALBUMARTIST = ARTIST when all tracks share the same main artist, ignoring "(feat. X)" / "feat." / "ft." guests. Compilations stay with the `compilation` rule. Existing installs get the new behaviour because it is the same rule.

P1-2. Pipeline ignores the suggested provider. Run the pipeline with the effective provider (assigned, else suggested), shown per album in the dialog ("OTOTOY (suggerito)" / "OTOTOY (suggested)") with a per-album select to change it; Apply also assigns it. Remove "Accept suggestions (N)". Move "Provider… / Assign to all" into the selection zone as "Assegna provider…" / "Assign provider…".

P1-3. Three tiers everywhere, by consequence, not by source:
- Blocks export (red): corrupt files, missing TRACKNUMBER.
- Needs a decision (amber, always expanded, one-click fix): album split ("Imposta ALBUMARTIST sull'album" / "Set ALBUMARTIST on the album"), inconsistent values, required tag missing, files already at the destination, cover only in the folder.
- Notes (neutral, collapsed, never counted): DR, true peak, clipping, upsampling/lossy suspicion, small or non-square cover, missing MD5 (filled at export), likely duplicate, no provider.
"Already in FLAC" lines move into the conflicts block. The plan header shows "1 da decidere" / "1 needs a decision" next to "No errors".

P1-4. Album card: one `AlbumStatus` component in three densities (album card, Status column in the list, Export rows).
- Always visible: title and subtitle (subtitle says "N modifiche non esportate" / "N unexported changes", replacing the "6 modified" badge); one status pill for the worst tier ("Pronto per l'export" / "Ready to export" green, "2 da decidere" / "2 to decide" amber, "Bloccato: 1 traccia corrotta" / "Blocked: 1 corrupt track" red); action items from the Block and Decision tiers only, one line each with an inline fix, at most 3 then "+N"; the provider select.
- Behind "Dettagli" / "Details" (closed, state remembered), as plain rows: integrity; analysis verdict with confidence and the Spectrogram link; DR, true peak, clipping; cover size and type; source format and conversion notes; destination check; path.
- Deduplication: one fact, one place; positive states never become badges ("intact", "CD consistent", "embedded", "Equivalent"); analysis suspicions merge into "Qualità sospetta (upsampling, possibile lossy)" with the spectrogram link; destinations merge into "Già esportato (FLAC, MP3)" / "Already exported (FLAC, MP3)", a decision only on the Export page; the pill counts only action items; severity follows the consequence.

P1-5. Album list: replace the four status columns (Integrity, Analysis, Warnings, Destinations) with one "Stato" / "Status" column (the pill, popover with items and fixes). Artist, Year, Tracks and Format move into the album cell subtitle, "da ALAC" / "from ALAC" as plain text. Provider evidence only as a tooltip on the select (no wrapping text). Drop the "embedded" badge under covers. Five columns, no horizontal scroll at 1024. "Inconclusive" must not use the same glyph as "not analysed".

P1-6. Grid defaults: remove Integrity and Analysis from the default columns (an icon in the File cell only when a track is not OK); always include the required-tags columns with empty cells highlighted; hide DISC when there is a single disc; side panel opens on selection by default below 1440 px; a "Tag mancante X" item is clickable: selects all tracks and focuses that field in the panel, which lists missing required tags as empty fields.

P1-7. Next step affordance: proposals A, C, E below.

## P2: should fix

P2-1. Export preview: count blocked albums ("1 album bloccato"), one sentence per problem with detail in a disclosure, for a corrupt file offer only "Escludi album" / "Exclude album" and "Forza…", preselect "Salta i file esistenti" / "Skip existing files", remove "To give up, just do not start the export.", add "Esporta senza gli album bloccati" / "Export without blocked albums".

P2-2. Run report: post-export outcomes (media servers, hooks, MD5 filled) as rows inside the run card; title "Completato con 1 avviso" / "Completed with 1 warning" when any outcome failed; one layout for media servers and hooks.

P2-3. Cleanup: "Pulisci workspace…" is the primary button inside the cleanup step (not in the top bar); remove "Compare with the references" from the report; an album skipped because it is already at the destination is an info line ("«X» è stato saltato (già presente a destinazione): resta nel workspace." / "“X” was skipped (already at the destination): it stays in the workspace."); remember the last cleanup mode.

P2-4. Archive folder: with exactly one archive root it is the default archive folder; preselect it in the picker; rename "Nessuna/None" to "Rimuovi" / "Clear".

P2-5. Phone destination default base path: `<root>/phone` (sibling, like flac_lite), never inside the MP3 folder.

P2-6. The phone destination is called "Telefono" / "Phone" everywhere, codec as a suffix ("Telefono (ALAC)"); add to both glossaries.

P2-7. Export profile form: collapse disabled destinations to one line; keep base folder, template and cover visible; ReplayGain, verify, playlist, extra files, fill MD5, manifest, checksums under "Avanzate" / "Advanced"; variables help once.

P2-8 (superseded by DESIGN 18.14: Settings is grouped by workflow phase, with a navigation list instead of six tabs). Settings: 6 tabs (Provider · Export · Generali · Notifiche · Dopo l'export · Backup e trasferimento, Backup and Import/export merged); delete "Prova template"; history retention moves to Generali; sticky save bar everywhere, autosave only for toggles.

P2-9. Workspace toolbar: selection zone only when something is selected; provider row removed (P1-2); "Chiudi workspace" neutral ghost button; Undo/Redo icon-only when disabled.

P2-10. Before the pipeline has run on an album, show "Pipeline da eseguire" / "Pipeline not run" (info) and do not count the warnings it would fix; merge `missing_tracknumber` into `tag_missing`.

P2-11. Zero-MD5 "not verifiable" and "no provider" are neutral notes, not in the summary counts.

P2-12. Copy: EN "Controls" → "Checks"; "Go to Export" → "Go to export"; "Accept the suggestions" goes away (P1-2); EN tab "Provider" → "Providers"; no "Use as cover" on the picture that already is the front cover; the Columns menu and headers use raw tag keys for every tag column (no mix of "Titolo" and "DISCTOTAL", no "N." vs "Traccia").

P2-13. "Inconclusive" gets its own glyph (covered by P1-5 for the list).

## P3: nice to have

- Folder browser: the root's "Open as workspace" is secondary; "38 FLAC" → "38 file audio" / "38 audio files".
- Purchases bell: one primary button, or the list moves into the Workspace empty state (E).
- Album page: the path appears once; the middle breadcrumb item that duplicates "Workspace" goes.
- Tools pages: breadcrumb and h1 do not repeat; Apply structure subtitle does not start with its name; its template defaults to the first profile; its preview says it uses the files in the chosen folder.
- Jobs bar: stop icon `CircleStop`.
- All-tracks view: album name not repeated on every row inside album groups.
- Plan warnings for split albums: no repeated "already in FLAC" lines.
- Rule cards: no "(solo avvisi)" followed by "Solo avvisi: …".
- Keyboard: a "skip to content" link.
- Player: an unplayable track says why and moves to the next one.

## Simplifying the main path

A. Workspace primary button follows the workflow: "Esegui pipeline…" while any album has not been processed; then "Vai all'export (N pronti)" / "Go to export (N ready)"; with blocked albums "Esporta N pronti" / "Export N ready" plus a one-line alert naming the blocked albums. One primary at a time; buttons keep fixed positions, only the style changes.

B. The pipeline uses the recognised provider (P1-2).

C. Export preview computes itself (debounced, on open and when albums or destinations change; "Ricalcola" becomes a secondary link). Steps 2 and 3 merge: "Avvia export" next to the summary, enabled when nothing blocks. Conflict choice preselected to "Salta". Spinner inside the step.

D. Collapse advanced options: export profile (P2-7), selection toolbar (P2-9), album Details (P1-4), Settings tabs (P2-8).

E. After cleanup, return to the Workspace; its empty state shows "Nuovi acquisti" / "New purchases" (the bell's list) with "Apri" / "Open" on each, above a "Sfoglia la sorgente" / "Browse source" disclosure; the bell becomes a counter linking there. After a clean run, the cleanup step mentions automatic mode: "Questo acquisto poteva andare in automatico: attiva la modalità automatica per OTOTOY" / "This purchase could have run automatically: enable automatic mode for OTOTOY".

F. Defaults: ALBUMARTIST and DISCNUMBER filled by the pipeline (P1-1); archive folder = the only root (P2-4); phone destination in its own folder (P2-5); side panel open on selection below 1440 (P1-6); last cleanup choice remembered.

## Keep as they are

Export step structure with corrupt files blocking and "Force…" as the escape hatch; cleanup safety (typed file count, list of albums to skip); spectrogram and crop dialog; player bar and jobs bar; dark theme; focus and tab order.

## Implementation notes (phase 22a)

Scope: P1-1 to P1-6 and proposals A, B, C, E, F (the P1-7 affordances). Measured on the OTOTOY sample (empty app to cleaned workspace, Italian and English, 1440 px): 7 clicks, 0 typed fields, 0 unguided decisions (before: 17 / 3 / 6). The clicks are: open the purchase, *Run pipeline…*, *Apply*, *Go to export*, *Start export*, *Clean up workspace…*, *Archive originals*. The purchase list is filled by the periodic check, which is not a click.

- **P1-1.** `compute_totals` (same rule, so existing installs get it) also fills `DISCNUMBER` (1 for a single disc, the folder's disc otherwise) and `ALBUMARTIST` (the ARTIST all tracks share, only when no track has an ALBUMARTIST). Guests are recognised conservatively by `tags.main_artist`: `feat.` / `ft.` / `featuring`, case-insensitive, bare or inside `()` / `[]`, with everything after them; `A & B`, `A, B`, `A x B` are not split. `compilation` runs before `compute_totals` in the seeded pipeline and now uses the same guest parser, so `A` and `A (feat. B)` are one artist and genuinely different artists still become *Various Artists*, which `compute_totals` then finds already set. The bulk action *Calcola totali* is unchanged (totals only).
- **P1-3.** `backend/flacflow/core/tiers.py` is the one place that gives findings a tier: pipeline check warnings get `tier`, the album summary gets `warning_items` (including the derived *cover only in the folder*), the export plan gets `warning_tiers` and `tiers` (`block`, `decision`, `note`). Files already at the destination (the existing files and the destination check's *already present* lines) are one decision, the conflicts block; each split album is one decision. The frontend maps tiers to colours (`components/AlbumStatus.tsx`) and builds the client-only items (integrity, analysis, destination check, provider) in `components/statusModel.ts` with the same rule. One-click fixes: *Unify to “X”*, *Crop to a square*, *Set ALBUMARTIST on the whole album* (export plan) and *Go to the field* (a missing tag: selects the album's tracks and focuses the field; `#/album/<id>?focus=TAG`).
- **P1-4 / P1-5.** `AlbumStatus` has three densities (`card`, `cell`, `row`). The list has five columns (select, cover, album with subtitle, provider, status) and no horizontal scroll at 1024 px. The *inconclusive* verdict glyph is no longer the dash of *not analysed*.
- **P1-6.** Integrity and Analysis columns are off by default (the *File* cell shows an icon for a corrupt track, a failed check or a suspect analysis); `layout.shown` is the opt-in. Saved layouts: only `hidden` and `shown` entries are the user's customisation, so a layout without them gets the new defaults (required columns appended after the saved order, DISC hidden for single-disc albums, side panel opening on selection below 1440 px unless `flacflow.panelAutoOpen` was set explicitly).
- **P1-2 / B.** `POST /api/pipeline/preview|apply` run each album with its effective provider (assigned, else suggested; `providers: {albumId: providerId|null}` is the user's choice per album); the plan carries `provider_source`; *Apply* assigns the provider (`provider_reason` cleared: it is the user's choice now). *Accept suggestions* is gone; *Assign provider…* is in the selection zone.
- **A / C / E / F.** As specified; see the README. The cleanup mode remembered is `keep` or `archive`, never `delete`. The archive folder defaults to the only archive root while the setting was never stored; *Clear* stores an explicit empty value.

Deliberately different from the review:

1. *Integrity / Analysis columns no longer appear on their own once a check has run* (the 21x behaviour): that is what pushed the tags off-screen at 1024 px. They appear when the user turns them on in *Columns*; a track that is not OK is flagged in the *File* cell. *Not verifiable* (zero MD5) is a note and gets no icon.
2. *Pipeline da eseguire* (P2-10) was implemented in part, because proposal A needs to know whether an album has been processed: `pipeline_pending` is true when the pipeline, with the provider it would use, would still change the album's tags. While it is true the pill says so and only a corrupt file counts as a block. It costs one extra pipeline run per album in the album list.
3. The album split is a decision only on the Export page: it depends on the destination templates, which the album card does not know.
4. *Cover only in the folder* is a decision without a one-click fix: no safe existing action embeds it.
5. The bell is a counter linking to the Workspace in every state; with a workspace open the Workspace shows an info line with the number waiting (the old popover is gone).
6. Export steps are renumbered 1 *Profile and albums*, 2 *Preview and start*, 3 *Cleanup* (the run view keeps 2 and 3). *Esporta N pronti* reaches the Export page through `?exclude=<ids>`.
7. The required tags of the grid and the side panel are a fixed list that mirrors the backend `REQUIRED_TAGS`, not the user's `check_required` configuration.
8. Not done here (P2/P3): the export blocked-albums wording, run report rows, cleanup button inside the step, phone destination naming, profile form, Settings tabs, and the other P3 items. Of P2-4 only the *None* to *Clear* rename of the archive folder button was done (the picker already starts from the effective folder).

## Implementation notes (phase 22c, part 1)

P3 items done (frontend only):
- Folder browser: the root's "Open as workspace" is secondary, the per-folder ones stay primary. Folder counts read "N file audio" / "N audio files" (the backend `scan_album_dirs` and `counts_as_source` already count every supported source format; the key stays `flac_count`). ZIP rows keep "N FLAC" because the ZIP import only accepts FLAC.
- Tools: breadcrumb "Tools › <name>" stays and the h1 is descriptive ("Check an exported folder", "Reorganise an exported folder", "Compare an export with the source"); new subtitles do not repeat the h1. The index page has no breadcrumb. Apply structure: the template starts as the FLAC template of the first profile; the live template preview (which used workspace tracks) is replaced by a line saying the preview comes from the files in the chosen folder.
- Jobs bar stop icon: `CircleStop`.
- Rule cards: the "(solo avvisi)" / "(warnings only)" suffix is removed (key `settings.warningsOnly` deleted); the descriptions already start with "Solo avvisi:" / "Warnings only:".
- Keyboard: "Salta al contenuto" / "Skip to content" link first in Layout, visible on focus, focuses `<main id="main-content">`.
- Player: on an audio error the toast gives the reason (corrupt integrity, decode, format, network, unknown) and, when there is a next track, announces it and moves on after 1.5 s; otherwise the player closes.
- Skipped: All-tracks view album-name repetition (rendered by `TrackGrid.tsx`, owned by the other agent).

## Implementation notes (phase 22b, settings)

Items P2-4 to P2-8 and the settings-side copy of P2-12.

- P2-4: the archive folder picker opens on the only archive root when no folder is set (`GeneralSettings`); the "Nessuna / None" button is "Rimuovi / Remove" (`common.remove`). The backend default (archive folder = the only root) is another change and is not touched here.
- P2-5: `Settings._sibling_default_base(name)` generalises the old reduced-FLAC rule; `phone_default_base()` is `<root>/phone` (or next to the FLAC folder), never inside or containing the FLAC / MP3 defaults. `default_base("opus")` no longer returns the MP3 folder: with the stock roots (`/export/flac`, `/export/mp3`) there is no valid sibling, the default is empty and the user chooses (a disabled phone destination with no folder still saves, like Reduced FLAC; enabling it without one gives "Scegli una cartella base per Telefono"). Existing profiles are not changed. Settings › Export shows a dismissible one-time notice (stored in the browser) when an enabled phone destination uses the same folder as MP3, suggesting `<parent>/phone`.
- P2-6: the backend `dest_label("opus")` returns the message `dest.phone` ("Telefono (ALAC)" / "Phone (ALAC)"), `dest.phone_any` without a codec; the frontend `destLabel` follows. All places go through these two (plan, run, history, hooks, media servers, restructure, profile form). Both glossaries in `docs/UX_REVIEW.md` have the new row. The Export page layout is untouched; its labels change through the shared label map.
- P2-7: a disabled destination is one line (checkbox, name, "Disattivata / Off"). Enabled: base folder, template with the live preview, cover options, codec/bitrate (phone) or encoder profile (MP3) or the 44.1/16 ceilings (Reduced FLAC) stay visible. Under "Avanzate / Advanced" (per destination, state remembered in the browser): ReplayGain, verify, playlist, extra files, MD5 fill, manifest, checksums, compression level of Reduced FLAC and the ALAC limits. The variables and functions help is shown once above the destinations.
- P2-8 (superseded by DESIGN 18.14: sections by workflow phase; this note describes the six-tab layout it replaced): six tabs (Providers · Export · General · Notifications · After export · Backup and transfer). Backup and Import / export are two sections of one tab. `TemplateTester` and the "Prova template" tab are deleted. History retention is a field in General (part of the general form); the History panel keeps "Svuota storico" and links to it. Old `?tab=` values (`provider`, `after-export`, `hooks`, `media-servers`, `file`, `import`, `import-export`, `template`) and a stored old tab map to the new tabs (`settingsTabOf`).
- Save model changed to the sticky "Unsaved changes" bar (via `useFormGuard`) for: media server cards, notification cards, the command-after-export section, pipeline rule cards (their own Save / Revert buttons are gone), the provider name (it saved on blur), and the backup schedule (its own Save button is gone). Existing guarded forms (export / encoder profiles, sanitization, general, provider clues and automatic mode) are unchanged. Still autosaving: the provider's "Use Common pipeline" toggle and the notification language select. A new media server or notification card is dirty only once something is typed; Revert closes it.
- P2-12: EN `workspace.controls` = "Checks", `workspace.goToExport` = "Go to export", EN tab "Providers" (IT stays "Provider"). `CoverPanel` hides "Use as cover" for the picture that already is the front cover of every selected track (not when "whole album" is on). Tag columns: `FIXED_LABELS` is now empty, so the Columns menu and the headers fall back to the raw tag key (TITLE, ARTIST, DISCNUMBER, TRACKNUMBER). Not done, because it lives in `TrackGrid.tsx` (owned by the other agent): its `SHORT_LABEL` still shows "N." for the TRACKNUMBER column header.
- Tests: the backend expectations of the destination labels ("Opus", "AAC", "ALAC") became "Telefono (Opus)" etc.; new tests cover `phone_default_base`.

## Implementation notes (phase 22, final)

Closes phase 22: the leftovers of P2 and P3, the 404 noise after cleanup, and a regression run of the merged result in a real browser (Italian and English, 1440 and 1024 px, light and dark).

- **P2-1 Export preview.** The header counts blocked albums ("1 album bloccato" / "1 blocked album") instead of per-destination errors. Each blocked album is one red block with one sentence per problem ("1 traccia corrotta"); the probable cause and the raw `flac -t` text are inside the "Technical detail" disclosure; the per-destination chips are gone. A corrupt album offers only *Escludi album* / *Exclude album* and *Forza…* / *Force…*; other problems (missing tag, template) keep *Open album* and *Run pipeline…* and also get *Exclude album*. *Esporta senza gli album bloccati* / *Export without blocked albums* sits next to *Avvia export* and removes every blocked album from the selection (same effect as the `?exclude=` seed from 22a, applied to the selection state). "To give up, just do not start the export." was already gone in 22a; the "Skip existing files" preselection too.
- **P2-2 Run report.** The post-export outcomes are rows of the run card under "Dopo l'export" / "After the export" with one layout (icon, label, text, optional disclosure): MD5 filled, ReplayGain (album details in a disclosure), one row per media server, one row per script (output tail in a disclosure). The separate cards are deleted. When the run is otherwise fine and any server, script or ReplayGain warning failed, the title is "Completato con N avvisi" / "Completed with N warnings" (profile name and destinations move to the subtitle) and the progress bar turns amber.
- **P2-3 Cleanup.** *Pulisci workspace…* is the primary button inside step 3 (the top bar keeps only *Nuovo export*); "Compare with the references" is removed from the report (the Tools menu keeps Compare). An album skipped because it is already at the destination is an info line (sky) with the specified wording ("«X» è stato saltato (già presente a destinazione): resta nel workspace."), the opt-in checkbox stays under it. Last-mode memory was done in 22a.
- **P2-9 Workspace toolbar.** The selection zone (count, Deselect, Merge, Assign provider) renders only while something is selected; *Chiudi workspace* is the neutral `ghost` button; Undo / Redo are icon-only while disabled (22a had not done it) and show their label when active. Provider row: removed in 22a.
- **P2-10.** `missing_tracknumber` and `missing_title` (album summary) are one finding `tag_missing`, one `warning_items` entry per tag (`{code: "tag_missing", tag, tier}`), with `tiers.missing_tag_tier` as the single rule shared with the pipeline check `rule.tag_missing` (TRACKNUMBER blocks, any other required tag is a decision). The frontend shows "Tag mancante: X" / "Missing tag: X" and still hides the summary item when the pipeline reports the same tag. Behaviour is equivalent; the catalog keys `warning.missing_title` and `warning.missing_tracknumber` became `warning.tag_missing`.
- **P2-12 leftover.** `SHORT_LABEL` is gone: the TRACKNUMBER column header is the raw key like the others.
- **P3 leftovers.** Album page: the path appears once (Details row, already so after 22a) and the breadcrumb is only the "Workspace" link (the current-page crumb repeated the h1). All-tracks view: when the rows are grouped under album headers the identity column is *File* instead of *Album* (the album name appears only on the group header); with grouping or headers off the Album column stays. Split albums: the "already exported (FLAC, FLAC)" list is de-duplicated by destination in the plan and in the album status. Purchases bell: nothing else to do (counter since 22a).
- **404 noise after cleanup.** `markWorkspaceClosed(qc)` (in `hooks/useWorkspaceLoaded.ts`) marks the workspace empty, cancels and removes the workspace-scoped queries at the moment the cleanup (or *Chiudi workspace*) closes it, so the queries gated on `useWorkspaceLoaded` stop; the two remaining ungated queries (`albums` in the track workbench and in the automatic-mode suggestion) are gated too. A full main path now logs no HTTP error and no console error.
- **Tests.** New backend test for the merged `tag_missing` finding; the tier test no longer mentions `missing_tracknumber`.

Regression run (real browser, sample library of 11 albums plus the OTOTOY purchase; fresh server per scenario): the main path is still 7 clicks and 0 typed fields in both languages; the library walk (pipeline with suggested providers, decisions, export with a phone destination, a media server and two hooks, one of which fails, cleanup with archive) works at 1440 and 1024 in light and dark with no horizontal scroll and no console error; Settings (6 tabs, sticky save bar, phone notice, archive picker), Tools pages, player, crop, spectrogram and the skip link work. Regressions found: none from the merges; the only defect was the 404 noise above.
