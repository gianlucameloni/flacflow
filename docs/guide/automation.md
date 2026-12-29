# Automation

New purchase detection, automatic mode, notifications, media servers and the command after export.

## New purchases

FlacFlow checks the first two levels of `/source` for folders containing supported audio and ZIPs containing FLACs. It leaves the files in place and hides purchases that are open in the workspace.

After export, choose *Keep originals* in Cleanup to leave your downloads where they are. A purchase moves to *Processed* when every source is covered by a successful export and the files still match. The same applies when you remove exported albums from the workspace or automatic cleanup keeps the originals. Closing the workspace alone leaves the purchase in the Inbox.

If a folder contains several albums, exporting one leaves the others in *New purchases*. Adding a new album to a processed folder brings the folder back. Open it to review the whole folder. When you open Workspace after a restart, FlacFlow restores completed purchases even if periodic checks are off. The preview uses the last verified decisions. The first inventory checks recorded purchases against the originals without starting automatic jobs or announcing arrivals.

*Check now* shows its progress in the jobs bar at the top. You can change pages while it runs. The counter shows purchases and folders checked. When Workspace knows how many albums it needs to read, the bar shows completed albums against the total. The jobs bar also shows when Workspace is building its first catalog and the album list is still incomplete.

FlacFlow compares source paths, sizes and modification times. When only a timestamp changes, a matching SHA-256 checksum keeps the purchase in *Processed*. Exports supply checksums when available. Marking a purchase manually reads the selected originals. The first manual check can take longer because it reads older sources whose saved paths, sizes and timestamps still match to establish checksums. A changed timestamp without a previous checksum needs review. A replacement that preserves all three attributes can still escape detection. Regular checks do not read the exported copies.

A CUE sheet that lists separate audio files in the same folder can accompany the tracks without counting as another source. If you split a single FLAC image with a CUE sheet, FlacFlow checks both the image and the sheet. Sheets with unclear or missing file references still need review.

### Why a purchase is still in the Inbox

Select the information button next to a purchase in *New purchases*. The details compare the last scan with the source records saved when albums left the workspace. They list files with a different size or modification time, paths with no record and missing CUE sheets for split albums. An incomplete scan or a purchase you restored can also keep it here. Choose *Check now* to refresh the list.

If you already exported the music, choose *Find previous exports* and reopen the details. The history check shows up to five source paths per issue, including copies that changed or are unavailable. A missing record alone cannot tell you whether the music was exported. Opening the details leaves the files and the Inbox unchanged.

### Review earlier exports

In *New purchases*, choose *Find previous exports* to compare the listed purchases with the local export history. This can take a while on network storage because FlacFlow reads the exported files to verify them. It preselects only complete matches. Each source FLAC must match a recorded path, size and audio MD5, and the verified output must still match its recorded SHA-256. A changed, missing or unverifiable copy can prevent a match. ZIPs, split CUE tracks and sources without a recorded audio MD5 need manual review.

The progress window shows the current path and how many purchases and files FlacFlow has checked. The percentage counts files, so it may pause while a large file is read. When you confirm, FlacFlow rechecks the selected matches and then checks each purchase against its source folder. Choose *Stop* during either check to leave all Inbox decisions unchanged. You can try again from the Inbox.

Select the purchases you have finished and choose *Mark as processed*. Review the paths before confirming. You can also do this without a history check. The decision covers every album in each selected purchase. Everyone managing this installation sees the same list. Clearing export history leaves these decisions intact.

In *Processed*, choose *Open* to work on a purchase again or *Restore to inbox* to put it back on the list. Neither action moves the originals.

### Check and organise purchases

Open the tray icon in the header to see the **Inbox**. The counter shows new purchases, including those that need attention. Use *Check now* to scan immediately, even when automatic checking is off. Close the current workspace before opening another purchase.

- In *New purchases*, select the purchases you want to defer or ignore. Use the status menu on a row to mark it as needing attention.
- To recover purchases, open *Ignored* or *Deferred*. Search by name or path, then tick individual rows or use the checkbox in the header to select every matching purchase. Click *Restore to inbox*. Changing the search or tab clears the selection.
- Use *Undo* at the bottom of the dialog to reverse the last status change while the dialog is open. If someone has changed the inbox since then, FlacFlow keeps the newer decisions. These actions leave the audio files untouched.

FlacFlow remembers ignored and deferred purchases and those needing attention across restarts. Automatic runs that need intervention retain their reason. Changed audio files or replaced ZIPs appear as new purchases after they settle. In Settings › Automation › New purchases, choose whether to check automatically and set the interval (5 minutes by default). Turning the check back on restores the last saved interval. The first scan sends one summary of active new purchases.

- A top-level container (`Acquisti`, `Bandcamp`) with no supported audio of its own is not a purchase: its folders and its
  ZIPs are, including when it contains only ZIPs. A folder touched less than 30 seconds ago is considered to be copying and is reported on the next check. A folder
  without audio is looked at again only if its date changes (or with *Check now*). Items that disappeared from the source are forgotten.

## Automatic mode

An option per provider (Settings › Automation › *Automatic mode*, a table with one row per provider), off by default, with: a switch, *Export even with warnings*,
an export profile (the first if none is chosen) and cleanup (*Leave the originals where they are* or *Archive originals*; deleting originals does not exist in automatic mode). Automatic archiving always moves the originals. It follows the [archive rules](cleanup.md#archive-rules) of Settings › Cleanup › Originals archive (or the archive folder when no rule matches), with the path kept from the source root by default, and always keeps both files when a name is taken: it never overwrites unattended.
If the chosen profile is deleted, the automatic mode of that provider switches off and FlacFlow reports it; a chosen profile that no longer
exists still stops the purchase with a reason, without falling back to another. The integrity check starts only after the purchase has been
recognized as automatic.

When a new purchase arrives (after startup: those already in `/source` at restart do not start on their own) and a provider has the mode
on, a job processes it in an internal workspace, which your workspace does not see and cannot touch:

1. opening and loading, integrity check, provider detection. If the purchase is not recognized with certainty as a provider
   with the mode on, the job leaves it to you without saying anything;
2. provider and Common rules, then validation (the rules' checks) and export preview with the path check;
3. if there are no errors (and no warnings, unless the provider allows them; information notes such as missing MD5s never stop the job), export with the provider's profile, file verification, the chosen cleanup;
4. notification *Automatic mode: purchase processed* and the internal workspace is discarded.

It never overwrites: an occupied path, a corrupt file, an error, a warning that is not allowed, a failed export or a failed cleanup
stops the job. In that case the source is not touched (nothing was written before the export), the
notification *Needs attention* arrives with the reason, and the purchase stays in the bell with that reason until its inbox state or source changes.
The outcome also shows in the bell (queued, processing, processed, needs attention) and in the history (informational only).
While the job is working, the job bar shows *Automatic mode* with the phase.

The app has a single workspace at a time, so the job uses that same space, marked as internal: if a workspace of yours is open the jobs stay
queued until you close it, and while a job is working you cannot open a workspace (a message explains why), nor start *Folder check* or
*Apply structure*. Starting any of these jobs and the automatic job taking the slot all go through a single lock, so they cannot overtake each other. A job starts only if no export, folder check or apply structure is running. The export
and cleanup notifications of the internal workspace are not sent: only one arrives. Media servers are notified as for any export.

### Assisted mode

Enable the provider's automatic mode and choose *Assisted* under *Mode*. When a new purchase is recognised with certainty, FlacFlow checks integrity, previews the provider and Common rules, and calculates paths with the saved export profile. The purchase opens in the regular Workspace with *Review preparation*, even if the checks found problems. A workspace already in use keeps the purchase queued.

Use *Review preparation* to see the current proposal. Use *Apply rules…* to approve the tag changes and the normal Export page to approve and start the export separately. The Export page initially selects the preparation's export profile. Source cleanup remains a separate choice after export. Preparation itself leaves the tags, destinations, and source files untouched. The per-provider mode is included when exporting and importing settings.

If the app stops during an automatic export, the interrupted purchase opens in the regular Workspace after restart. Review the export report and recover the missing files before deciding how to handle the originals. No cleanup runs automatically on restart.

### Simulate automatic mode

With a workspace open, choose *Simulate automatic mode…* in its header. The preview uses the saved recognition settings, provider and Common rules, warning policy, export profile and current destination paths. It shows the proposed audio paths by album, whether the purchase would proceed and what would stop it. A purchase with mixed or uncertain providers is handled as one purchase, so the automatic job would stop before exporting any of its albums.

The simulation calculates changes in memory and uses the latest available integrity results. If a check is still needed, run *Verify integrity* and reopen the simulation. It shows the configured cleanup policy. Destination contents and source integrity can still change before a real run.

## Notifications

Settings › Automation › Notifications. You can add several destinations, each with its own switch and the events it cares about:
export finished (with counts and errors), export failed or interrupted, cleanup completed, new purchases found, integrity problems found, problems found by the folder check, media server scan failed, command after export failed, purchase processed automatically, purchase needing attention, backup failed.

- ntfy: server URL, topic, optional token (`Authorization: Bearer`), priority 1-5.
- Gotify: URL, application token, priority 0-10.
- Generic webhook: URL, POST method, JSON body with the placeholders `{event}`, `{title}`, `{message}`, `{app}`, `{version}` (inserted already
  escaped so they sit inside the quotes of a JSON string) and optional headers.
- Only `http://` and `https://` addresses are allowed. Sending happens in a separate thread with a 5 second timeout and a single retry
  (not for 4xx errors): it never slows down or blocks an export. The outcome of the last send is shown on each destination and errors
  go to the log. *Send test notification* sends a message immediately.
- Tokens and header values are stored in the database, are never returned by the API (you can only replace or remove them) and are not
  in the settings file, except with the *Include secrets* checkbox (off by default) in Import / export. When importing a file without secrets,
  an existing notification keeps its credentials only when the name, provider, URL scheme, host and port match.
  Enter credentials again after moving a destination. A Gotify target imported without its token stays disabled.
  Notifications do not follow redirects. Use the final server URL.

## Media servers

Settings › Automation › Media server refresh. After a successful export FlacFlow asks the configured servers to update the library. You can
add several servers, each with its own switch. If you change the scheme, host or port of the URL, the stored secret is not
reused: it must be entered again (with an import the server stays off until you do). FlacFlow does not follow redirects from
servers: a redirect is an error, so the keys do not end up at another address.

- Navidrome: Subsonic API `startScan` with username and password (token and salt authentication, the password never travels in
  clear text). Navidrome has no partial scans: a full library scan starts.
- Jellyfin: API key (`X-Emby-Token` header). Partial scan with `POST /Library/Media/Updated` and the paths of the albums
  written, or the full library with `POST /Library/Refresh`.
- Plex: token (`X-Plex-Token`) and one or more section ids. Partial scan with `/library/sections/{id}/refresh?path=…` for each folder
  and section, or the whole section without `path`.
- For each server: the destinations that trigger the scan (for example only FLAC), path mapping and maximum time per request
  (default 10 seconds, a single retry on network errors and 5xx). The mapping replaces the prefix in the container with the one
  the server sees (`/export/flac` with `/music/flac`; the longest prefix wins, even with a Windows path as the target).
  Without mappings, paths go to the server as they are. A folder that the mappings do not cover, or more than 50 folders, triggers a full refresh.
- The folders sent are those of the albums written in the export (the common folder of the tracks, discs included) for the
  chosen destinations. If the export wrote nothing for those destinations (everything skipped), nothing starts. A scan starts
  even if some files in the export failed, as long as the export has finished and something was written.
- *Test* checks the address and credentials without starting a scan (`ping` for Navidrome, `/System/Info` for Jellyfin, the list of
  sections for Plex, which reports nonexistent ids).
- Requests go out in a separate thread after the export ends, one thread per server: a slow or offline server neither delays nor blocks
  the export, which counts as finished at once. The outcome appears as a row of the export report (updated as soon as it finishes) and on the
  server (last request).
- An error is never an export error: it is a warning in the report and a notification with the event *Media server: scan failed* (to be enabled in the notifications).
- Passwords, keys and tokens are stored in the database, are never returned by the API (you can only replace or remove them) and are not in the
  settings file, except with the *Include secrets* checkbox (off by default) in Import / export. When importing a file without secrets, an
  existing server with the same name keeps its own, and a new server stays off until you enter them.

## Command after export

Settings › Automation › *Commands after export*. After a successful export FlacFlow can run a script of yours: refresh a Beets library, sync with `rsync`,
call a webhook, and so on. The web interface can never run arbitrary commands:

- Where the scripts live: in the `hooks` folder of the configuration volume (`/config/hooks` in the container). You put them there **on the host**
  (for the Unraid stack, `/mnt/user/appdata/flacflow/hooks`) with `chmod +x`. FlacFlow creates the folder at startup if it is missing.
  The interface cannot upload, create, edit or delete a script, and has no field for a command, a path or arguments.
- What counts as a script: only regular, executable files directly in that folder, with a name made of letters, digits, `.`, `-` and `_`. Symbolic links,
  sub-folders and any other file are ignored and never listed. The hooks folder cannot be a symbolic link. Neither the folder nor its scripts may be world-writable. Only what is in the folder can run.
- What the interface does: it lists those files and, for each, lets you switch it on, choose the destinations that trigger it (a script runs when the run wrote
  files to one of them), the maximum time (default 300 seconds, up to 3600) and whether it also runs for *automatic mode* runs (default yes). These options are stored in the
  database, travel in the settings file (script names and options only, no secrets) and, when importing, an entry whose script is not in this installation's folder is kept switched off with a warning.
- How it runs: after a run that ended successfully (same moment as the media servers), in the background: the export never waits for it and never fails because of it. The script is started
  **without a shell and without arguments**, with the destination's base folder as working directory (the first destination that triggered it), in its own process group, as the user FlacFlow runs as
  (`PUID`/`PGID`). **FlacFlow never runs scripts as root**: if the process is root nothing starts and the report says so. Scripts run one after the other, in the order of the list.
  On timeout the whole process group is killed, children included.
- Environment: only `PATH`, `HOME` and `LANG` of FlacFlow plus:

  | Variable | Value |
  |---|---|
  | `FLACFLOW_EVENT` | `export_done` |
  | `FLACFLOW_RUN_ID` | id of the run |
  | `FLACFLOW_PROFILE` | name of the export profile |
  | `FLACFLOW_DESTINATIONS` | destinations that wrote files, comma separated (`flac,mp3,opus,flac_lite`) |
  | `FLACFLOW_AUTOMATIC` | `1` for an automatic mode run, otherwise `0` |
  | `FLACFLOW_RESULT` | path of a JSON file describing what was written; it lives in a temporary folder under `/config/tmp` and is deleted when the script ends |

- The JSON file (`schema` 1; paths are relative to the destination's `base_path` unless called `absolute`; only files written in this run):

  ```json
  {
    "schema": 1,
    "event": "export_done",
    "run_id": 7,
    "profile": "Standard",
    "automatic": false,
    "started_at": "2026-12-08T10:00:00",
    "finished_at": "2026-12-08T10:02:31",
    "destinations": [
      {
        "id": "flac",
        "label": "FLAC",
        "base_path": "/export/flac",
        "albums": [
          {
            "album_id": 3,
            "name": "Rina — Blue",
            "folder": "Rina/Blue",
            "folder_absolute": "/export/flac/Rina/Blue",
            "files": [
              { "kind": "track", "path": "Rina/Blue/01. One.flac", "absolute": "/export/flac/Rina/Blue/01. One.flac", "status": "verified" },
              { "kind": "cover", "path": "Rina/Blue/cover.jpg", "absolute": "/export/flac/Rina/Blue/cover.jpg", "status": "verified" }
            ]
          }
        ]
      }
    ]
  }
  ```

  `kind` is `track`, `cover`, `extra`, `manifest`, `playlist`, `checksum` or `lrc`; `status` is `verified` or `written` (verification off).
- Report: the run report has a row for each script (under "After the export") with the outcome (succeeded, failed, timed out, not run, script missing), the exit code, the duration and the
  last 4 KB of its output (stdout and stderr together). A failure, a timeout or a refusal is a warning in the report and a notification with the event *Command after export: failed*
  (to be enabled in the notifications); the export stays successful.

Sample script `/config/hooks/beets-import.sh`: it imports every album folder written to the FLAC destination into Beets (without touching the files) and, if you like, copies the
new folders to another machine. It uses `python` (always in the image: the Python of FlacFlow itself) to read the JSON file:

```sh
#!/bin/sh
# runs in the destination's base folder, with no arguments
set -eu
python - "$FLACFLOW_RESULT" <<'PY' | while IFS= read -r folder; do
import json, sys
doc = json.load(open(sys.argv[1]))
for dest in doc["destinations"]:
    if dest["id"] == "flac":
        for album in dest["albums"]:
            print(album["folder_absolute"])
PY
  beet import -q -A "$folder"            # or: rsync -a "$folder" backup:/music/
done
echo "run $FLACFLOW_RUN_ID ($FLACFLOW_PROFILE): done"
```

Notes: the container image includes neither `beet` nor `rsync` nor `ssh`, and a script can only use what exists in the image or is mounted into it (a static binary in the
`hooks` folder works). A small script that talks to another service over the network works well, for example Beets' web plugin or a webhook. Scripts and the folder are yours: FlacFlow only runs what you placed
there, so keep the folder writable only by you. Do not set `PUID=0`: with root FlacFlow refuses to run scripts.

## See also

[Settings](settings.md), [Export](export.md).

### Manual purchase queue

Select purchases in the inbox and add them to the queue. They appear in selection order and remain queued across restarts. *Open next purchase* opens one workspace. After cleanup closes that workspace, the report offers the next purchase. You can also return to the inbox or remove any queued purchase. If the first item disappears or is deferred, processed or ignored, restore it or remove it to continue.

Deferring or ignoring a purchase while it waits for automatic processing removes it at the next automatic claim. An automatic job already processing that purchase continues.
