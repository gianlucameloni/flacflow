# Settings

How the settings are organised, the interface language, import and export of the configuration, and backups.

## How Settings is organised

Use **Search settings** above the sidebar or the menu on smaller screens. The same names and keywords work in **Ctrl+K** or **⌘K** anywhere in FlacFlow. Try **Discogs** for *Online metadata* or **scrobbling** for *Last.fm*. The sidebar keeps your search while you open different results. Clear it to see every section.

Check the label beside the heading before changing a preference. *This device* covers local choices such as playback. *Entire installation* covers shared settings such as EQ presets. Other labels flag external services and changes that need a restart. In *History and privacy*, the server keeps each profile’s history, while the browser exclusion applies only to the browser you’re using.

**Workspace**

- *Rules*: the providers, the editor of each provider (name, rules, *Use common rules (after these)*, recognition clues), the common rules and the rule suggestion card. The provider editor shows one line, *Automatic mode: on / off · edit*, that opens [Automatic mode](automation.md#automatic-mode).
- *Provider recognition*: the threshold and the margin for recognising a provider (see [Provider recognition](workspace.md#provider-detection)), with *Restore default* on each number, and a link to the clues of each provider.
- *Reading the source* controls how FlacFlow handles imported `*_ORIGINAL` tags. For example, a file with `TITLE=Wind` and `TITLE_ORIGINAL=風` can reopen with `TITLE=風` and `TITLE_INTL=Wind` in the workspace. The default asks once per workspace. Choose automatic recovery to restore eligible fields on load, or *Keep as found* to leave them alone. Recovery is one undoable edit. Conflicting values and ambiguous credits stay as found for review. The source files stay intact. The section also sets the disc folder regex (with a live test on sample names; it must contain a `(?P<disc>…)` group), the names of the images treated as covers when files have no embedded one (default `cover, folder, front, albumart, album`) and the DSD conversion rate (see [Other source formats](workspace.md#other-source-formats)). Changes apply from the next workspace load: an open workspace is not scanned again. This is the only place that says so.
- *Tags* defines the schema, including required and recommended tags and the ordered list of tags that the side panel of the album page shows for the whole album when no track is selected (default `ALBUM, ALBUMARTIST, DATE, GENRE, DISCTOTAL, LABEL, COMPILATION`). Add a tag name, remove it or move it up and down; *Defaults* restores the list. Tag names follow the usual rule (printable ASCII, no `=`); an empty list is allowed. The side panel's *Customize fields…* link opens this section.
- *Tag formats* controls which values count as valid for tags such as dates. Review formatting issues and proposed corrections in the workspace.
- *Checks and analysis* lets you turn the small cover warning on or off, set the minimum side (500 px by default) and choose *Analyse automatically after loading* (see [Quality checks](quality.md)).
- In *Online metadata*, choose how to rank international suggestions. For 春の歌, an official edition might say “Spring Song” while a romanized edition might say “Haru no Uta”. Automatic uses the default ranking. A preference changes which available candidate comes first. You can still pick another name or enter your own. You can add a Discogs personal token for [metadata](workspace.md#international-titles) and a [personal fanart.tv key](https://fanart.tv/get-an-api-key/) for [album covers](quality.md#find-a-better-cover). Both are optional.

  Under **Edition priority**, add up to six markets. Drag them or use the arrows to set the order. The numbers show priority. For example, with **1. US**, **2. JP**, **3. IT**, each provider favours the first market in that list with a compatible edition. A saved choice or an exact identifier still takes precedence. Leave the global list empty to keep the existing search behaviour.

  In **Provider overrides**, clear **Use global order** to set a different order for one provider. An empty override leaves that provider on its default. These settings apply to everyone on the installation and travel with a settings export.

  MusicBrainz searches the preferred markets together and can widen the search if none match. Discogs prioritises versions before fetching up to five tracklists. Cover Art Archive follows MusicBrainz. Experimental iTunes uses national stores, skipping Worldwide and Europe. Each extra store may require more requests. This setting leaves language preferences, fanart.tv, LRCLIB and direct Bandcamp links unchanged.

  On desktop or in a container, paste the personal key into the fanart.tv field. *Test* checks it against a known public album without saving it. *Save* stores it in the local database. To delete it, choose *Remove* and then *Save*. Neither credential appears in the settings JSON, even if you include secrets. Protect your database backups.

  A nonempty `FLACFLOW_FANART_API_KEY` or `FLACFLOW_DISCOGS_TOKEN` overrides the corresponding field. The supplied Compose files pass both variables through. If a field says *from environment*, change or unset that variable and restart the app or recreate the container. Removing an override restores any previously saved value.

**Export**

- *Export profiles*: the destinations of each profile. A destination that is off is a single line; the others show base folder, path template and cover options, and keep ReplayGain, verification, playlist, extra files, MD5 fill, manifest, checksums and the ALAC limits under *Advanced*. *Preselected in the Export step* says that the destination is ticked when you open the Export step. Next to *International titles in exported files* a *Titles format…* link opens *File names*. The template variables and functions are explained once at the top.
- *MP3 encoder profiles*: the LAME settings.
- *File names*: the name sanitisation table and the format of the international titles (`{original} ({international})` by default; it must contain both placeholders; each destination has the *International titles in exported files* option).
- *Export history*: choose *Forever* or a fixed duration (90 days by default) and the *Open the history* link. The history itself is in Tools › Export history.

**Cleanup**

- *Originals archive*: the archive roots and their status, the archive folder and the archive rules (where the originals of each source folder go; see [Archive rules](cleanup.md#archive-rules)). The Cleanup page links here from the archive option.

**Library**

- *Home and browsing* sets the opening view and the order and visibility of Home sections on this device.
- *Playback* controls gapless playback, ReplayGain and the saved queue on this device.
- *Equalizer* manages [shared presets](#eq-presets).
- [Listening profiles](tools.md#listening-profiles) lets you add listeners and choose a default for new browsers.
- *History and privacy* opens the same controls as [Listening privacy](tools.md#listening-history) in Library. Excluding this browser also stops it sending plays to Last.fm.
- *Last.fm* connects the original listening profile. See [Scrobble to Last.fm](tools.md#scrobble-to-lastfm). Its key, shared secret and connection stay out of the settings JSON, even if you include secrets. `FLACFLOW_LASTFM_API_KEY` and `FLACFLOW_LASTFM_SECRET` override the saved values.
- [Subsonic server](tools.md#listen-with-a-subsonic-client) lets players browse and stream indexed exports.

**Automation**

- *New purchases*: turn automatic checks on or off and choose the interval (5 minutes by default). See [Automation](automation.md).
- *Automatic mode*: a table with one row per provider: on or off, the export profile (by name), cleanup (leave the originals or archive), whether it exports even with warnings, and a badge when *Archive* is chosen but no archive folder is set. A row expands to the editor of that provider's automatic mode. See [Automatic mode](automation.md#automatic-mode).
- *Notifications*: ntfy, Gotify and webhook destinations and the notification language (see [Notifications](automation.md#notifications)).
- *Media server refresh*: Navidrome, Jellyfin and Plex (see [Media servers](automation.md#media-servers)).
- *Commands after export*: scripts that FlacFlow runs after an export (see [Command after export](automation.md#command-after-export)).

Notifications, media servers and the command after export show an empty state that says what they are for and offers *Add*
(the command after export lists the scripts found on the server: they are not added from the interface).

**System**

- *Performance* lets you set the number of simultaneous audio processes (1–32, default 2). MP3 encoding, analysis and verification share these slots. Export audits and comparisons with existing audio each use up to eight of the available slots. Start with the suggested range for your CPU and lower the limit if the computer feels slow. Restart FlacFlow to apply it. This setting stays on this machine. On a server, an explicit `MAX_ENCODERS` takes precedence.
- Under *Performance*, set how long the server keeps [recent checks](tools.md#recent-checks). Enter 15 to 10080 minutes (7 days). The default is 1440 minutes (24 hours) from completion. Saving a shorter period immediately removes results older than that period. Increasing it later cannot restore them.
- *Language*: the interface language (see below).
- *Appearance*: the interface theme (*Default*, *Archive*, *Console* or *Glass*); applies immediately, only to that browser. On Mac, you can also show or hide Now Playing in the menu bar here or in the FlacFlow menu.
- *Backup*: scheduled and manual backup of the configuration (see [Configuration backup](#configuration-backup)).
- *Import and export settings*: a single JSON file (see below).
- *Experimental features* includes two temporary iTunes options while we review [Apple’s licence requirements](https://performance-partners.apple.com/resources/documentation/itunes-store-web-service-search-api). Both are off by default. You can enable metadata and international names, cover searches, or both. These settings apply to everyone on the server and stay out of exported settings. Searches send album and artist details to Apple. Enabling artwork search does not grant permission to reuse images. You can also enable [offline AccurateRip verification](quality.md#check-a-cd-rip-against-an-accuraterip-reference) if you have a local `dBAR` file. This setting is off by default, applies to the whole server and stays out of settings JSON files.
- *Information*: the version and the configuration that comes from the environment, read-only: export, archive and reference roots with their status, the staging folder, the LRCLIB address and the allowed hosts.

### Check for updates

In **System › Information**, select **Check for updates on GitHub** to compare your version with the latest release and read the release notes. Your browser contacts GitHub only when you click. The request leaves out your library details and installed version. For development builds, FlacFlow shows the latest release without trying to compare versions.

Update through the same channel you used to install FlacFlow. The check itself installs nothing.

## Links and old addresses

A section has an address of the form `/#/settings?tab=<group>&section=<id>`. The groups are
`albums` (Workspace), `export`, `cleanup`, `library`, `automation` and `system`.
Copy the address of an open section to share its link. In Rules, `?provider=<id>` selects a provider.
Links from [Library consistency](tools.md#library-consistency) can also open a specific common rule, export destination or encoder.
Older System links to `equalizer` and `subsonic` open the corresponding Library sections.

The names of the old tabs still work and land on the right section: `providers` and `provider` open *Workspace › Rules*,
`export` and `template` *Export › Export profiles*, `general` *Reading the source*, `notifications` *Automation › Notifications*,
`media`, `media-servers` and `after-export` *Automation › Media server refresh*, `hooks` *Automation › Command after export*,
and `backup`, `file`, `import` and `import-export` *System › Backup*. The last section you looked at is remembered by the browser.

## One save bar

Use *Save* in the bar at the bottom of the page to keep your changes, or
*Revert changes* to undo them. This includes the checkboxes beside each rule
and *Use common rules (after these)*. If you switch sections or leave the page
with unsaved changes, FlacFlow asks what to do with them.

In *Rules*, choose an album and click *Test all the rules* to preview the
checked rules with your current edits. The *Test* button on an individual
rule lets you try it even when its checkbox is clear. Neither test changes
the workspace. After saving, run the rules in the workspace to review and
apply the edits.

The notification language saves automatically. Interface language and theme
changes take effect immediately in your browser. Numeric fields have a
*Restore default* button.

## Interface language

The interface is available in Italian and English. Pick the language under *Settings › System › Language* (*Automatic (browser)*, Italiano or English); it applies at once, only to that browser. The language of the notifications sent to ntfy, Gotify and webhooks is chosen separately under *Settings › Automation › Notifications* (*Notification language*).

## Import and export of the settings

*Settings › System › Import and export settings* writes and reads a single JSON file (`{"format": "flacflow-settings", "version": 1, …}`) with
providers and rules (Common included), encoder and export profiles, sanitization, notifications, media servers, command-after-export settings (script names and options) and general
settings (notification and media server secrets only if requested). The import validates everything (rules, parameters, templates, regexes), shows a preview
of what will be added / replaced / removed and then applies it in a single transaction (or nothing).

- *Merge*: entries with the same name are replaced, new ones are added, the rest stays; the
  common rules are replaced only if the file contains one (non-empty); the sanitization table
  is merged.
- *Replace all*: providers and profiles not present in the file are deleted; albums of the
  open workspace assigned to a deleted provider are left without a provider. The confirmation says what is taken away, from
  the preview of that file (for example *This will delete: 3 providers, 2 export profiles*).

## Playback

Each device remembers your choices for gapless playback, ReplayGain and the Library queue. Turn off *Remember the Library queue and position* to clear the saved queue. The current queue keeps playing until you close or reload FlacFlow.

### EQ presets

In *Settings › Library › Equalizer*, choose *Create preset* or click a name to edit
it. Use *Preset actions* next to the name to rename, duplicate, export or delete
a preset. Deletion asks for confirmation. Anyone who uses this installation can see the saved presets. If you have older
presets in your browser, choose *Copy to settings* to share them. A preset with a
name already in use stays in the browser.

The settings file includes your custom presets. *Merge* updates presets with the
same name and keeps the others. *Replace all* uses the list in the file. Older
files without an EQ section leave your presets alone. The file never stores the
player volume or the EQ switch. EQ starts off.

### Moving just the EQ presets

Choose *Download all presets · JSON* to take your collection to another installation.
For one preset, choose *Preset actions › Export preset*. FlacFlow JSON keeps the
name, preamp and every band. Parametric TXT works with Equalizer APO and AutoEq
profiles. You can also import the same parametric format with a `.peq` extension.

For TXT and PEQ, the preview suggests the filename without its extension and
shortens it to 80 characters. Edit the name before saving. If the name already
exists, the preview suggests a copy such as *Headphones (2)*.

Choose *Import EQ file* to review the curve before saving. To [hear the preset first](workspace.md#comparing-by-ear), open *Import EQ file* from the player’s equalizer with a track selected. FlacFlow keeps existing
presets by default. Choose *Replace presets with the same name* to update them.
The limit is 100 presets, 12 bands per preset and 1 MiB per file.

TXT and PEQ support a global preamp and peak (PK), low shelf (LSC) and high shelf (HSC)
filters. If a shelf has a different Q, the preview shows both curves and asks
you to accept the difference. TXT export uses the shelf response you hear.
If the file uses GraphicEQ or another unsupported command, the message points
to the line to check. For AutoEq, choose the parametric file.

## Configuration backup

Settings › System › Backup. Every day, and on demand with *Back up now*, FlacFlow saves a copy of the configuration in `/config/backups`.
Each backup is a pair of files with the same date:

- `flacflow-backup-AAAAMMGG-HHMMSS.db`: a consistent copy of the SQLite database, made with SQLite's backup API, so it is correct even while the app is running;
- `flacflow-backup-AAAAMMGG-HHMMSS.json`: the settings in the same format as Import / export.

FlacFlow writes each file under a temporary name and renames it when ready. If only one file remains, you can still download it.

- Schedule: on by default, every day at 03:30 in the container's time zone (the `TZ` variable). Time, activation and number of copies are changed in the section.
  The backup does not use the job slot and does not slow down exports or analyses; two backups cannot run together (a second manual request gets `409`).
- Retention: the last N copies (default 7, minimum 1; *Restore default* resets it). Only complete pairs count toward the limit. After each backup, FlacFlow deletes older pairs and keeps any standalone files.
- Secrets: the JSON contains no secrets, except with the *Include secrets in the backup* checkbox (off by default). Notification tokens and media server secrets
  are stored in the database, so the database copy always contains them: protect the `backups` folder as you protect the database.
- Errors: a failed backup is written to the log, shown in the section (last result) and notified with the event *Backup failed*.
- The section lists the backups with date and size and lets you download the JSON and the database and delete a copy (with confirmation).

Restoring settings: download the backup's JSON and import it from Settings › System › Import and export settings.

## Restore defaults

Open **Settings → System → Import and export settings → Restore defaults** on any installation. Choose **Preview reset**. Check the profiles, providers, devices and destinations listed there, then confirm. On a shared server this changes settings for everyone. Finish running jobs first. If another user changes settings, review a new preview.

FlacFlow restores the built-in rules and encoders. It resets export options and keeps distinct sets of destination paths. It removes custom providers, duplicate profiles, saved EQ presets, notification targets, media servers, hook registrations, API credentials stored in settings and Subsonic device access. It disables automatic processing and scheduled folder checks. Script files and environment variables stay in place.

Music, workspace edits, library folders, playlists, history, archive mappings and retention limits stay in place. Albums assigned to a removed provider lose that assignment. Reload the page when prompted. The reset clears interface preferences including language, theme and grid layouts only in the current browser or app.

Before applying changes FlacFlow saves a verified SQLite copy and any Subsonic device file under `reset-backups/before-reset-…` inside the configuration folder. The reset stops if the copy fails. These copies contain secrets and remain until you remove them. Browser preferences are outside the backup. To undo a reset, stop FlacFlow, save your current configuration separately, then follow the database restore steps below using the saved database and matching `subsonic-devices.json` if present. Restoring an old database discards subsequent database changes.

## Before upgrading or going back to an older version

Stop FlacFlow and save a separate copy of the entire configuration folder before upgrading. In a container this is the host folder mounted at `/config`. For a desktop installation, use the folder passed to `--config` or the [default config folder](local.md#where-your-files-go).

When startup needs to change an existing database schema, FlacFlow first saves and checks a SQLite copy in `migration-backups` inside that folder. The filename includes the old revision and UTC time, for example `before-0053-20261219T090000Z-abcdefgh.db`. Allow space for a full database copy. If the copy fails, startup stops before the migration. Check free space and permissions, then restart.

These copies contain saved credentials. Keep them private. Scheduled backup retention leaves them alone. After you verify the upgrade and have another backup, you can remove older copies manually. A fresh installation or an update with no schema change creates no migration copy. An update from a version that already migrated your database cannot recreate an earlier snapshot.

### Restore a database

An older version may refuse to open a newer database. If you see “Can't locate revision” or a message about an unknown revision, use the version that last opened the database or restore a compatible copy.

1. Stop FlacFlow, including any containers using this configuration. Save the current configuration folder separately. Restoring an older copy loses database changes made since that copy.
2. Choose a database from `migration-backups` or `backups` that predates the incompatible change. For a full configuration backup, restore the matching folder instead. Restore the database and `subsonic-devices.json` from the same backup to keep device assignments consistent. Importing the settings JSON alone cannot restore the library.
3. Move the current `flacflow.db` and any `flacflow.db-wal` and `flacflow.db-shm` files out of the config folder together. Copy the chosen database into that folder as `flacflow.db`. Keep the original backup.
4. Start the compatible release and check your library, export profiles and pending edits before writing files. A database restore cannot undo changes to audio files on disk.

## See also

[Deploy](deploy.md#data-backup), [Automation](automation.md).
