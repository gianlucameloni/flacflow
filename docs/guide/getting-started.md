# Getting started

This guide takes a first purchase from the source folder to the export and the cleanup. The guides quote the English interface labels.

## Before the first run

FlacFlow needs the volumes described in [Deploy](deploy.md#volumes): `/source` for the purchases, the export folders and `/config` for its state. The interface is at `http://<unraid-ip>:8080`.

The default export profile is *Standard* (FLAC and MP3 with the original cover). Profiles and encoder profiles are edited under *Settings › Export › Export profiles* and *MP3 encoder profiles* (see [Export profiles](export.md#export-profiles-and-encoder-profiles)). The initial providers and the Common pipeline are described in [Rules](rules.md#initial-providers-and-common-pipeline).

On the empty Workspace, *Your first export* shows the source path and the enabled destinations in your export profile. Use *Browse source* to open a purchase or *Edit export profiles* to change a destination. These paths are on the server. If you use Docker, set the volume mounts in your container configuration. *Hide setup guide* remembers your choice in this browser.

## How it works

- Source files are never modified. Edited tags and covers live in an *overlay* in the database;
  new files are written only at export. The only code that touches the source folder is the final
  cleanup (move / delete), always after confirmation.
- Rules and exports always show a preview of what will change before applying it.
- Nothing is overwritten without confirmation: path conflicts and files that already exist must be confirmed.
- Changes in the workspace can be undone: *Undo* (`⌘Z`) and *Redo* (`⇧⌘Z`, or `Ctrl`), active only in the
  Workspace and on the album pages (each undo shows a toast and invalidates the export preview in progress).
  The `?` key (or the *Keyboard shortcuts* button) opens the list of all shortcuts.

## Navigation and jobs

The main menu is Workspace · Tools ▾ · Settings. There is one *Workspace* item for the whole work session: it stays highlighted on the Workspace, on an album page, on the Export page and on the Cleanup page. Its badge follows the phase of the session: the number of albums once a workspace is loaded, "N to export" when some albums still have to be exported after a run, and an amber "Cleanup pending" once everything was exported and the cleanup is left to do. The tooltip has the detail.

While a workspace is loaded, the Workspace, album, Export and Cleanup pages show three steps under the title: *Albums and tags*, *Export* and *Cleanup*. They are links and you can use them in any order. The current step is highlighted, a completed one has a check, and *Export* gets an amber dot when you changed tags after the last export. *Cleanup* is greyed out (with a tooltip saying why) until an export of this workspace has finished successfully. With no workspace loaded the steps are hidden and `#/export` goes back to the Workspace. On every page, a status bar below the header lists the running jobs (integrity, analysis, destination check, export, folder check, apply structure, comparison) with *Stop*.

The *Tools* menu is described in [Tools](tools.md).

## The main path

1. Open a purchase. The empty Workspace lists the *New purchases* found in the source, each with an *Open* button (the inbox icon in the header shows how many are waiting and opens the same list), above *Browse source*, open from the start, for picking any subfolder (e.g. `Acquisti/2026-12 OTOTOY`): every `.flac` inside it is read and grouped into albums. ZIP files and other source formats are covered in [Workspace](workspace.md#opening-purchases). There is one workspace at a time, and it is a work session. If the container restarts while it is open, your work is still there as you left it. When you close it (or after the cleanup that follows an export), edits, history, analyses and comparisons are discarded, and reloading the same folder starts again from the original files.
2. Apply the rules. Each album shows one *Status* pill (see [Status of an album](workspace.md#status-of-an-album)) and its provider. An album without a provider shows the suggested one as "OTOTOY (suggested)": that is the provider whose rules are applied. The primary button of the bar follows the workflow: *Apply rules…* while some album has not been processed, then *Go to export (N ready)* (or *Export N ready* with a one-line alert naming the blocked albums). In the *Apply rules…* dialog every album has a provider select (change it per album); *Apply* writes the tags and assigns that provider to the album. *Assign provider…* sets one provider on the selected albums. *Apply rules…* and *Go to export* sit at page level (next to the *By album | All tracks* switcher, or in the album card on the album page); the toolbar under them is the same in the album list, the *All tracks* view and the album page, and becomes a selection bar as soon as you select something. Everything works on the selection or, with nothing selected, on everything (see [Toolbar and selection bar](workspace.md#toolbar-and-selection-bar)). *Assign provider…* appears in the selection bar while albums are picked. *Close workspace* is a neutral ghost button; *Undo* / *Redo* are icon-only while there is nothing to undo or redo. A per-track diff appears (tags added / changed / removed, and the findings that need a decision).
3. Edit tags in the tag grid, per album or over *All tracks*: see [Tag grid](workspace.md#tag-grid).
4. Export (step *Export*), with a preview of every file before anything is written: see [Export](export.md#export-page).
5. Clean up the workspace (step *Cleanup*): *Remove from workspace*, *Archive originals* or *Delete sources and remove*: see [Cleanup](cleanup.md). *Cleanup* is a page of its own (`#/cleanup`), like *Export*. The cleanup runs in the background with a progress bar; when it ends you see its report and *Continue* lands on the Workspace with a toast ("Workspace cleaned up. Open the next purchase."); its empty state lists the next purchases. After a partial cleanup you land on the Workspace with the albums that are left, and the steps start again from *Albums and tags*.

FlacFlow does not remember what has already been exported: whatever remains in the source still has to be processed, and what is already at the destination shows up in the destination check (see [Destination check](quality.md#destination-check)).

## See also

[Workspace](workspace.md), [Export](export.md), [Cleanup](cleanup.md), [Automation](automation.md).
