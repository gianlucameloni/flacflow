# Settings

The settings tabs, interface language, import and export of the configuration, and backups.

## Interface language

The interface is available in Italian and English. Pick the language under *Settings › General* (*Interface language*: *Automatic (browser)*, Italiano or English); it applies at once, only to that browser. The language of the notifications sent to ntfy, Gotify and webhooks is chosen separately under *Settings › Notifications* (*Notification language*).

## Settings tabs

Settings has six tabs: *Providers*, *Export*, *General*, *Notifications*, *After export* and *Backup and transfer*. Old links
(`/settings?tab=file`, `tab=template`, ...) still open the right tab.

One save model: every form (providers' name, clues and automatic mode, rules, export and encoder profiles, sanitization, general, notifications, media servers, command after export, backup schedule) is saved with the
*Unsaved changes · Revert changes · Save* bar at the bottom of the page; changing tab or page with pending changes shows a warning. Only simple toggles save by themselves (*Use common rules (after these)*, the notification language), with a temporary *Saved*.

- Providers: providers, their rules and the common rules.
- Export: export profiles, encoder profiles, the filename sanitization table. A destination that is off is a single line; the others show
  base folder, path template and cover options, and keep ReplayGain, verification, playlist, extra files, MD5 fill, manifest, checksums and the ALAC limits under *Advanced*.
  The template variables and functions are explained once at the top.
- General: disc folder regex (with a live test on sample names; it must contain a
  `(?P<disc>…)` group), names of images treated as covers when files have no embedded
  one (default `cover, folder, front, albumart, album`), minimum cover side for the cover warning, automatic analysis, the DSD conversion rate (see [Other source formats](workspace.md#other-source-formats)), interval of the new purchases check, how long to keep the export history (days; Tools › Export history keeps *Clear history*) the archive folder and the archive rules (where the originals of each provider go; see [Archive rules](cleanup.md#archive-rules)). Saved in the
  database: the `FLACFLOW_DISC_REGEX` variable provides only the initial value. Changes apply
  from the next workspace load.
- Album fields (in General): the ordered list of tags that the side panel of the album page shows for the whole album when no track is selected (default `ALBUM, ALBUMARTIST, DATE, GENRE, DISCTOTAL, LABEL, COMPILATION`). Add a tag name, remove it or move it up and down; *Defaults* restores the list. Tag names follow the usual rule (printable ASCII, no `=`); an empty list is allowed. The list is part of the settings file. The side panel's *Customize fields…* link opens this tab.
- International titles (in General): the format of the exported names (`{original} ({international})` by default; it must contain both placeholders) and the optional Discogs token (write-only, never in the settings file;
  the `FLACFLOW_DISCOGS_TOKEN` variable wins and is shown as *from environment*). Each destination in Export has the *Append international titles* option. See [International titles](workspace.md#international-titles).
- After export: Media server (Navidrome, Jellyfin and Plex, see [Media servers](automation.md#media-servers)) and Command after export (see [Command after export](automation.md#command-after-export)).
- Notifications: ntfy, Gotify and webhook destinations (see [Notifications](automation.md#notifications)).
- Backup and transfer: two sections. *Backup*: scheduled and manual configuration backup (see [Configuration backup](#configuration-backup)). *Import / export*: a single JSON file (`{"format": "flacflow-settings", "version": 1, …}`) with
  providers and rules (Common included), encoder and export profiles, sanitization, notifications, media servers, command-after-export settings (script names and options) and general
  settings (notification and media server secrets only if requested). The import validates everything (rules, parameters, templates, regexes), shows a preview
  of what will be added / replaced / removed and then applies it in a single transaction (or nothing).
  - *Merge*: entries with the same name are replaced, new ones are added, the rest stays; the
    common rules are replaced only if the file contains one (non-empty); the sanitization table
    is merged.
  - *Replace all*: providers and profiles not present in the file are deleted; albums of the
    open workspace assigned to a deleted provider are left without a provider.

## Configuration backup

Settings › Backup and transfer. Every day, and on demand with *Back up now*, FlacFlow saves a copy of the configuration in `/config/backups`.
Each backup is a pair of files with the same date:

- `flacflow-backup-AAAAMMGG-HHMMSS.db`: a consistent copy of the SQLite database, made with SQLite's backup API, so it is correct even while the app is running;
- `flacflow-backup-AAAAMMGG-HHMMSS.json`: the settings in the same format as Import / export.

Files are written under a temporary name and renamed at the end: a listed backup is always complete.

- Schedule: on by default, every day at 03:30 in the container's time zone (the `TZ` variable). Time, activation and number of copies are changed in the tab.
  The backup does not use the job slot and does not slow down exports or analyses; two backups cannot run together (a second manual request gets `409`).
- Retention: the last N copies (default 7, minimum 1). After each backup the extra ones are deleted.
- Secrets: the JSON contains no secrets, except with the *Include secrets in the backup* checkbox (off by default). Notification tokens and media server secrets
  are stored in the database, so the database copy always contains them: protect the `backups` folder as you protect the database.
- Errors: a failed backup is written to the log, shown in the tab (last result) and notified with the event *Backup failed*.
- The tab lists the backups with date and size and lets you download the JSON and the database and delete a copy (with confirmation).

Restoring settings: download the backup's JSON and import it from Settings › Backup and transfer › Import / export.

Restoring the database (manual procedure):

1. Stop the container.
2. Copy the chosen `.db` file from `/config/backups` to `/config/flacflow.db`, replacing the existing one.
3. Delete `/config/flacflow.db-wal` and `/config/flacflow.db-shm`, if present.
4. Start the container. At startup the migrations bring the database to the schema of the version in use.

## See also

[Deploy](deploy.md#data-backup), [Automation](automation.md).
