# FlacFlow

FlacFlow is a self-hosted web application for tidying purchased FLAC albums (OTOTOY, Bandcamp, HDtracks, Qobuz…) before they go into your library. It is an ETL tool and does not manage your library. Source files are never modified: edited tags and covers live in an overlay in the database, and new files are written only at export.

```
 EXTRACT                     TRANSFORM                          LOAD
 pick a subfolder         →  provider rules + manual edits   →  FLAC export  (template)
 of /source = workspace      in the tag grid                    MP3 export   (template + encoder)
                                                                 Phone export: Opus, AAC or ALAC (optional)
                                                                 reduced FLAC, 16 bit and 44.1/48 kHz (optional)
                                                                 → workspace cleanup, start over
```

## Features

- Provider detection and rules to normalize tags: [Workspace](docs/guide/workspace.md#provider-detection), [Rules](docs/guide/rules.md).
- A spreadsheet-style tag grid with side panel, covers, undo and playback: [Workspace](docs/guide/workspace.md#tag-grid).
- Path templates with variables, conditions and functions: [Templates](docs/guide/templates.md).
- FLAC and MP3 export, plus Phone (Opus, AAC, ALAC) and Reduced FLAC: [Export](docs/guide/export.md), [Destinations](docs/guide/destinations.md).
- A preview of every change before anything is written, and verification of each file afterwards: [Export](docs/guide/export.md#post-export-verification).
- Integrity check, spectral analysis, dynamic range and cover checks: [Quality checks](docs/guide/quality.md).
- ZIP archives and ALAC, WAV, AIFF and DSD sources: [Workspace](docs/guide/workspace.md#opening-purchases).
- Compare, Folder check, Export history, and Apply structure and tags (bring exported MP3, Phone and Reduced FLAC files up to date from the processed FLACs): [Tools](docs/guide/tools.md).
- Cleanup and archiving of the originals: [Cleanup](docs/guide/cleanup.md).
- New purchase detection, automatic mode, notifications, media servers and a command after export: [Automation](docs/guide/automation.md).

## Quick start

A minimal `compose.yaml` (the complete one, with the optional volumes and variables, is in the repository):

```yaml
services:
  flacflow:
    image: ghcr.io/gianlucameloni/flacflow:0.39.0
    container_name: flacflow
    restart: unless-stopped
    ports:
      - "8080:8080"
    environment:
      PUID: "99"
      PGID: "100"
      TZ: "Europe/Rome"
      FLACFLOW_ALLOWED_HOSTS: "flacflow.home.lan,192.168.1.10"
    volumes:
      - /mnt/user/Music/Acquisti:/source
      - /mnt/user/Music/FLAC:/export/flac
      - /mnt/user/Music/MP3:/export/mp3
      - /mnt/user/appdata/flacflow:/config
```

Adapt the paths, then open `http://<host>:8080`. The Unraid and Portainer steps, every environment variable and the reverse proxy are in [Deploy](docs/guide/deploy.md).

First steps in the interface:

1. In the Workspace, press *Open* on a purchase from *New purchases*, or pick a subfolder with *Browse source*.
2. Press *Run pipeline…* to apply the provider rules, then fix what the grid flags.
3. Press *Go to export* (or the *Export* step under the title), check the preview and press *Start export*.
4. Press *Clean up workspace…* (the *Cleanup* step opens it once an export has finished) and choose what happens to the originals.

The full walk-through is in [Getting started](docs/guide/getting-started.md).

## Security

- FlacFlow has no built-in authentication: anyone who can reach the port can read and delete the mounted files. Keep it on the LAN or behind a VPN or a reverse proxy.
- Always set `FLACFLOW_ALLOWED_HOSTS` to the names and IPs you use to open the interface. It protects against DNS rebinding.
- Details and a Caddy example: [Deploy](docs/guide/deploy.md#reverse-proxy-caddy).

## License

FlacFlow is licensed under the [GNU General Public License, version 3 only](LICENSE) (GPL-3.0-only).

## Interface languages

The interface is available in Italian and English, chosen under *Settings › System › Language*. See [Settings](docs/guide/settings.md#interface-language).

## Documentation

- [Getting started](docs/guide/getting-started.md): first run and the main path.
- [Workspace](docs/guide/workspace.md): opening purchases, album status, tag grid, providers.
- [Rules](docs/guide/rules.md): rule types and the Common pipeline.
- [Templates](docs/guide/templates.md): variables, conditions, functions, sanitization.
- [Export](docs/guide/export.md): profiles, preview, verification, ReplayGain, extras, history.
- [Destinations](docs/guide/destinations.md): Phone (Opus, AAC, ALAC), playlists, Reduced FLAC.
- [Cleanup](docs/guide/cleanup.md): cleanup modes and archiving originals.
- [Quality checks](docs/guide/quality.md): integrity, spectral analysis, DR, covers, destination check.
- [Tools](docs/guide/tools.md): Compare, Folder check, Apply structure and tags, reference folders.
- [Automation](docs/guide/automation.md): new purchases, automatic mode, notifications, media servers, hooks.
- [Settings](docs/guide/settings.md): settings by workflow phase, import and export, backup.
- [Deploy](docs/guide/deploy.md): Unraid, Portainer, environment variables, Caddy, upgrades.
- [Development](docs/guide/development.md): local setup, tests, container build.

## Versions and images

Images are published to GHCR on every release, for `linux/amd64` and `linux/arm64`. Pin an exact version in deployments (for example `ghcr.io/gianlucameloni/flacflow:0.39.0`) and update it after reading the release notes. The tags `0.39`, `0` and `latest` are also published. See [Deploy](docs/guide/deploy.md#image-and-versions).
