# Deploy

Use the [Compose file](https://github.com/gianlucameloni/flacflow/blob/main/compose.yaml) with Docker or Portainer. On Unraid you can also install the [user template](https://gianlucameloni.github.io/flacflow/unraid.html) from the Docker tab.

Before upgrading, [back up your configuration and check how to restore a compatible database](settings.md#before-upgrading-or-going-back-to-an-older-version).

## Volumes

The left side of each mount is a folder on your server. The right side is the path FlacFlow sees.
If you already use FlacFlow, keep your current host folders when updating Compose.
For instance, replacing your purchases path with the example below would show an empty
inbox if your albums are still in the old folder.

| Path in the container | Contents | Unraid example |
|---|---|---|
| `/source` | Purchased albums (read; modified only by the cleanup: delete or archive) | `/mnt/user/Music/Purchases` |
| `/export/flac` | FLAC destination (default root and base folder) | `/mnt/user/Music/FLAC` |
| `/export/mp3` | MP3 destination (default root and base folder) | `/mnt/user/Music/MP3` |
| `/config` | SQLite database, covers, thumbnails | `/mnt/user/appdata/flacflow` |
| `/archive` (optional) | Archived originals (*Archive originals*), separate from source and exports | `/mnt/user/Music/OriginalsArchive` |
| `/reference` (optional) | Reference folders, read-only, for *Compare* and *Folder check* | `/mnt/user/Music/ExistingLibrary` (mounted with `:ro`) |

Alternatively, a single volume (e.g. `/mnt/user/Music/Exports:/export`): a volume mounted on `/export` is
recognised by itself, and the base folders are then chosen in the export profiles.

Don't combine the two. With only `/export/flac` and `/export/mp3` mounted, `/export` is a folder of the image
owned by root, so nothing can be created directly in it (and setting `FLACFLOW_EXPORT_ROOTS=/export` would not change that).
Settings › Export › Export profiles shows a warning that names the writable subfolders. FLAC and MP3 exports still work,
but the default Phone and Reduced FLAC folders (`/export/phone`, `/export/flac_lite`) cannot be created.
List the mounted volumes instead (for example `/export/flac,/export/mp3,/export/phone`, with a third
volume for the phone), or mount a single volume on `/export`.

Optional, for *Archive originals*: a dedicated volume separate from the exports and the source, for
example `/mnt/user/Music/OriginalsArchive:/archive` (in `compose.yaml` the line is already there, commented out);
mounting it on `/archive` is all it takes, and the archive folder is then chosen in Settings › Cleanup › Originals archive.

**Roots by convention.** `/export` (a single export volume), `/archive` and `/reference` are used when a volume is
*mounted exactly there* and the matching variable (`FLACFLOW_EXPORT_ROOTS`, `FLACFLOW_ARCHIVE_ROOTS`,
`FLACFLOW_REFERENCE_ROOTS`) is empty or unset; an empty value, such as a `${VAR}` of a stack left blank, counts as unset.
A plain folder that is not a mount point is never used, so the features stay off until a volume is there. Set a
variable only for other container paths or for several roots; it always wins over the convention.

For reference folders see [Tools](tools.md#reference-folders).

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `PUID` / `PGID` | `99` / `100` | User and group the app runs as (Unraid: `nobody:users`); `/config` is assigned to them |
| `UMASK` | `002` | Permissions of created files (`002` → files 664, folders 775) |
| `MAX_INTEGRITY_WORKERS` | `2` | Parallel integrity checks per workspace or reference folder. Set to 1 or 2 on mechanical drives. The shared process limit still applies. |
| `MAX_ENCODERS` | `2` | Overrides the shared audio process limit in Settings. Leave unset to use the saved value. |
| `TZ` | — | Time zone, e.g. `Europe/Rome` |
| `ROOT_PATH` | empty | Only if the app is served under a subpath by the proxy |
| `FLACFLOW_EXPORT_ROOTS` | empty: a volume on `/export`, else `/export/flac,/export/mp3` | Allowed export roots (container paths, comma-separated); see [Export roots and base folders](export.md#export-roots-and-base-folders) |
| `FLACFLOW_ARCHIVE_ROOTS` | empty: a volume on `/archive`, else none | Allowed archive roots for *Archive originals*; see [Archiving originals](cleanup.md#archiving-originals) |
| `FLACFLOW_REFERENCE_ROOTS` | empty: a volume on `/reference`, else none | Read-only reference roots for *Compare* and *Folder check* (container paths, separated by colons or commas); see [Reference folders](tools.md#reference-folders). A root ignored because it overlaps another can no longer be read, but FlacFlow does not write to it anyway |
| `FLACFLOW_STAGING` | `/config/staging` | Area where ZIPs opened as a workspace are extracted; see [ZIP archives as source](workspace.md#zip-archives-as-source) |
| `FLACFLOW_ZIP_MAX_ENTRIES` / `_MAX_BYTES` / `_MAX_RATIO` / `_FREE_MARGIN` | `20000` / 50 GB / `200` / 512 MiB | Safety limits when opening a ZIP (bytes for `_MAX_BYTES` and `_FREE_MARGIN`) |
| `FLACFLOW_DISC_REGEX` | regex `CD1`/`Disc 2`/… | Initial value of the disc regex (then changed in Settings › Workspace › Reading the source) |
| `FLACFLOW_FANART_API_KEY` | empty | Optional [personal fanart.tv key](https://fanart.tv/get-an-api-key/) for extra album covers. A nonempty environment variable overrides the key in Online metadata. |
| `FLACFLOW_DISCOGS_TOKEN` | empty | Optional Discogs personal access token for the [international titles](workspace.md#international-titles) lookup. Wins over the token saved in Settings › Workspace › Online metadata; without any token Discogs is not asked |
| `FLACFLOW_LASTFM_API_KEY` / `FLACFLOW_LASTFM_SECRET` | empty | API key and shared secret of your own Last.fm application for [scrobbling](tools.md#scrobble-to-lastfm). Nonempty values override the ones saved in Library › Last.fm. Connect the profile in Settings afterwards |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | Comma-separated addresses of trusted reverse proxies whose forwarding headers Uvicorn should use |
| `FLACFLOW_ALLOWED_HOSTS` | `*` | Comma-separated list of accepted `Host` headers: protection against DNS rebinding. **Always set it**, e.g. `flacflow.home.lan,192.168.1.10` (the name on the Caddy proxy + the LAN IP/name you open the UI with); `*` = no check. `127.0.0.1`, `localhost` and `::1` are always accepted, so the container healthcheck works |

## User and permissions

The container starts as root only to apply `PUID`/`PGID`/`UMASK` and drops
privileges right afterwards (`setpriv`). When database or directory ownership differs, the entrypoint assigns
`/config` and its contents to `PUID:PGID`, excluding `/config/hooks`. It discards root’s supplementary groups. If
`PUID` matches a known user in the image, that user's groups are initialized, otherwise only
the `PGID` group remains. Base images are pinned by digest (`@sha256`, see `Containerfile`).

## Running as a fixed user (`user:`)

With `user: "99:100"` in the compose file the container starts unprivileged. The entrypoint skips the root part (`PUID` and `PGID` are ignored, `UMASK` is still applied) and runs the app directly. Compared with `PUID`/`PGID`:

- The entrypoint no longer changes the ownership of `/config`, so `/mnt/user/appdata/flacflow` must already belong to 99:100. If Docker creates it, it is owned by root and the database cannot be written. Fix it with:

  ```sh
  config=/mnt/user/appdata/flacflow
  mkdir -p "$config" && find "$config" -path "$config/hooks" -prune -o -exec chown -h 99:100 {} +
  ```

  An installation that already ran with `PUID`/`PGID` is already owned correctly.
- The same applies to a separate `FLACFLOW_STAGING` volume and to `/config/tmp`. Keep `/config/hooks` administrator-owned. Mount it read-only when possible. The entrypoint preserves its ownership. Executable scripts and their folder must not be world-writable or symlinks.
- Supplementary groups are not initialised: only the primary group applies. Use `group_add:` in the compose file if the user needs more.

`/source`, `/export`, `/archive` and `/reference` are never chowned in either mode. Command-after-export scripts run as that user in both modes, and running the container as root is refused for them.

## Image and versions

This guide follows the latest release. The installation templates may point to an earlier release while maintainers check the packages.

Stable images support Linux on x86-64 and ARM64. Choose a tag according to how you want to handle updates.

```
ghcr.io/gianlucameloni/flacflow:0.210.2         # exact release
ghcr.io/gianlucameloni/flacflow:0.210         # latest patch of the 0.210 series
ghcr.io/gianlucameloni/flacflow:0             # latest 0.x
ghcr.io/gianlucameloni/flacflow:latest
```

Pin an exact version and check the [release notes](https://github.com/gianlucameloni/flacflow/releases) before upgrading.

A browser tab left open during an update reloads once when you open a page whose files have changed. If music is playing, FlacFlow asks you to reload instead.

On wide screens the header shows the running version next to the logo.
On an edge build, select **DEV** to see the full version, build time and GitHub commit.
For troubleshooting, `/api/version` reports the version, channel, base version,
commit, build time and current database schema revision. Local builds may lack
a commit or timestamp.

Prioritize updates that protect audio, metadata or backups. Before updating the stable channels, check the package checksums, test an installation and verify that the image is available for both architectures.

For maintainers, **Desktop release** publishes each platform independently. Retry the affected platform from Actions. The portable ZIP run prepares a `stable-channels-<version>` artifact for Compose, Unraid and their documentation. The [Homebrew Cask](development.md) follows the published Mac disk image independently. After the multi-architecture image is ready, review `stable-channels.patch` and apply it with `git apply stable-channels.patch` in the usual channel update branch. To regenerate it locally, run `python3 packaging/channels.py --version X.Y.Z --archive flacflow.zip` using Python 3.11 or later and the matching release download. Run `python3 packaging/channels.py` without arguments to check all four files against the image version in `compose.yaml`.

The image includes Python 3.12, `lame`, `flac` and static builds of `ffmpeg` and `ffprobe`.

### Try Edge and return to Stable

Use `ghcr.io/gianlucameloni/flacflow:edge` for the latest verified development build on either architecture. To test a particular revision, use `edge-` followed by the first 12 characters of its Git commit, for example `edge-abcdef123456`. Edge moves independently of `latest` and the numbered Stable tags.

1. Record your Stable image tag and the `schema_revision` from `/api/version` if available. Stop FlacFlow and save a private copy of the entire host folder mounted at `/config`.
2. Run Edge with a separate copy of that folder and disposable audio. Keep the original configuration for Stable. Never run two instances against the same database.
3. Before changing an existing schema, FlacFlow checks a SQLite snapshot in `migration-backups`. A failed snapshot stops the upgrade. A build that keeps the same schema makes no snapshot.
4. To go back, stop Edge and start the pinned Stable image with its original configuration. If you upgraded in place, [restore a compatible backup](settings.md#restore-a-database) first. Restoring a backup loses later database edits and leaves any changes to audio files on disk.

## Portainer stack

1. In Portainer: *Stacks → Add stack*, paste the contents of `compose.yaml` and set the version to use in `image:`
   (e.g. `ghcr.io/gianlucameloni/flacflow:0.210.2`).
2. Adapt the four volumes to your paths and, if needed, `PUID` / `PGID` (Unraid: `99` / `100`).
3. *Deploy the stack*; the interface is at `http://<unraid-ip>:8080`.

The container has a healthcheck (`/api/health`) already defined in the compose file.

## Reverse proxy (Caddy)

**FlacFlow has no authentication**: anyone who can reach the port can read and delete the mounted
files. Keep it on the LAN only (or behind a VPN) and, if you want a name and internal HTTPS, use a proxy:

```caddyfile
flacflow.example.lan {
    reverse_proxy <ip-unraid>:8080
}
```

Also set `FLACFLOW_ALLOWED_HOSTS` with the proxy name and the LAN IP (see the [environment variables](#environment-variables)): without it, a hostile
web page could reach the app through DNS rebinding. Cover uploads over 25 MB
are rejected early based on `Content-Length`.

If Caddy serves the app under a subpath, set `ROOT_PATH`. Event streaming
(progress) uses Server-Sent Events: Caddy's `reverse_proxy` handles them without special options.

## Data backup

- Copy `/config` (in the example `/mnt/user/appdata/flacflow`): it contains the database (settings,
  providers, history, the current workspace with its edits), covers and thumbnails.
  Keep database backups private. A database backup includes any Discogs token, fanart.tv key or Last.fm credentials you saved in Settings, along with the Last.fm connection.
- In addition, Settings › System › Import and export settings › *Download settings (JSON)* produces a portable JSON file
  with the configuration only (providers, rules, profiles, sanitization, general settings): useful for
  restoring it on a new installation. The JSON omits the current workspace, the Discogs token, the fanart.tv key and the Last.fm credentials and connection.
  Check for other credentials before sharing an export, especially if you selected *Include secrets*.

Restoring the configuration and the database from a backup is described in [Configuration backup](settings.md#configuration-backup).

## See also

[Development](development.md), [Settings](settings.md).
