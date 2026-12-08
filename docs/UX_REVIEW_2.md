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

P2-8. Settings: 6 tabs (Provider · Export · Generali · Notifiche · Dopo l'export · Backup e trasferimento, Backup and Import/export merged); delete "Prova template"; history retention moves to Generali; sticky save bar everywhere, autosave only for toggles.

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

## Implementation notes (phase 22b, settings)

Items P2-4 to P2-8 and the settings-side copy of P2-12.

- P2-4: the archive folder picker opens on the only archive root when no folder is set (`GeneralSettings`); the "Nessuna / None" button is "Rimuovi / Remove" (`common.remove`). The backend default (archive folder = the only root) is another change and is not touched here.
- P2-5: `Settings._sibling_default_base(name)` generalises the old reduced-FLAC rule; `phone_default_base()` is `<root>/phone` (or next to the FLAC folder), never inside or containing the FLAC / MP3 defaults. `default_base("opus")` no longer returns the MP3 folder: with the stock roots (`/export/flac`, `/export/mp3`) there is no valid sibling, the default is empty and the user chooses (a disabled phone destination with no folder still saves, like Reduced FLAC; enabling it without one gives "Scegli una cartella base per Telefono"). Existing profiles are not changed. Settings › Export shows a dismissible one-time notice (stored in the browser) when an enabled phone destination uses the same folder as MP3, suggesting `<parent>/phone`.
- P2-6: the backend `dest_label("opus")` returns the message `dest.phone` ("Telefono (ALAC)" / "Phone (ALAC)"), `dest.phone_any` without a codec; the frontend `destLabel` follows. All places go through these two (plan, run, history, hooks, media servers, restructure, profile form). Both glossaries in `docs/UX_REVIEW.md` have the new row. The Export page layout is untouched; its labels change through the shared label map.
- P2-7: a disabled destination is one line (checkbox, name, "Disattivata / Off"). Enabled: base folder, template with the live preview, cover options, codec/bitrate (phone) or encoder profile (MP3) or the 44.1/16 ceilings (Reduced FLAC) stay visible. Under "Avanzate / Advanced" (per destination, state remembered in the browser): ReplayGain, verify, playlist, extra files, MD5 fill, manifest, checksums, compression level of Reduced FLAC and the ALAC limits. The variables and functions help is shown once above the destinations.
- P2-8: six tabs (Providers · Export · General · Notifications · After export · Backup and transfer). Backup and Import / export are two sections of one tab. `TemplateTester` and the "Prova template" tab are deleted. History retention is a field in General (part of the general form); the History panel keeps "Svuota storico" and links to it. Old `?tab=` values (`provider`, `after-export`, `hooks`, `media-servers`, `file`, `import`, `import-export`, `template`) and a stored old tab map to the new tabs (`settingsTabOf`).
- Save model changed to the sticky "Unsaved changes" bar (via `useFormGuard`) for: media server cards, notification cards, the command-after-export section, pipeline rule cards (their own Save / Revert buttons are gone), the provider name (it saved on blur), and the backup schedule (its own Save button is gone). Existing guarded forms (export / encoder profiles, sanitization, general, provider clues and automatic mode) are unchanged. Still autosaving: the provider's "Use Common pipeline" toggle and the notification language select. A new media server or notification card is dirty only once something is typed; Revert closes it.
- P2-12: EN `workspace.controls` = "Checks", `workspace.goToExport` = "Go to export", EN tab "Providers" (IT stays "Provider"). `CoverPanel` hides "Use as cover" for the picture that already is the front cover of every selected track (not when "whole album" is on). Tag columns: `FIXED_LABELS` is now empty, so the Columns menu and the headers fall back to the raw tag key (TITLE, ARTIST, DISCNUMBER, TRACKNUMBER). Not done, because it lives in `TrackGrid.tsx` (owned by the other agent): its `SHORT_LABEL` still shows "N." for the TRACKNUMBER column header.
- Tests: the backend expectations of the destination labels ("Opus", "AAC", "ALAC") became "Telefono (Opus)" etc.; new tests cover `phone_default_base`.
