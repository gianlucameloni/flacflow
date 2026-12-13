# <img src="docs/assets/flacflow.svg" width="32" alt=""> FlacFlow

Clean up album tags and covers before you add a purchase to your music library. Run FlacFlow on your computer or a home server and open it in your browser. It works with downloads from Bandcamp, OTOTOY, Qobuz and HDtracks, as well as folders of your own.

Edits stay in a local database. You can compare the original filenames with the proposed ones, then export a FLAC copy for your library and a smaller copy for your phone in one pass. The originals stay where they are unless you choose to move or delete them during cleanup.

![Seven albums in the workspace, five ready to export and two awaiting a decision](docs/assets/workspace.png)

## Try FlacFlow

Start with the sample albums if you want to try an export before pointing FlacFlow at your music. Open the desktop launcher in the extracted ZIP and enter `D`, or start the command-line launcher with `--demo`. Press Ctrl+C to stop the server and discard the samples and their exports.

| Where you want to run it | How to get started |
| --- | --- |
| macOS, Linux or Windows | Download the [release ZIP](https://github.com/gianlucameloni/flacflow/releases/latest) and follow the [setup instructions](docs/portable.md) for uv and the audio tools. Windows support is experimental. |
| macOS with Homebrew | [Install from the tap](docs/homebrew.md) and run `flacflow --demo`. This builds the current `main` branch. |
| Home server | Use [Docker Compose](#docker-compose) or the [Unraid template](docs/unraid.md). |
| Source checkout | [Build the interface and launch locally](docs/guide/local.md). |

The [online guide](https://gianlucameloni.github.io/flacflow/) walks through the first purchase and explains how to set up each destination.

## What you can do

- Open [folders or ZIP downloads](docs/guide/workspace.md#opening-purchases), including ALAC, WAV, AIFF and DSD sources. Use [rules](docs/guide/rules.md) to fix recurring issues with a shop’s tags.
- Edit tracks in the [tag grid](docs/guide/workspace.md#tag-grid), save [column layouts](docs/guide/workspace.md#column-layouts) and revisit earlier edits in the [timeline](docs/guide/workspace.md#edit-timeline). Press `Ctrl+K` or `⌘K` to [find a command](docs/guide/workspace.md#command-palette).
- Check covers and audio integrity. Download an [album quality report](docs/guide/quality.md#album-quality-report) with spectral findings, dynamic range, true peak and clipping.
- Start with a [player profile](docs/guide/export.md#starter-profiles), choose a [folder layout](docs/guide/templates.md#ready-made-naming-templates) and check the preview. Export to FLAC, MP3, Opus, AAC, ALAC or reduced-resolution FLAC and [verify the results](docs/guide/export.md#post-export-verification).
- [Copy missing tracks](docs/guide/tools.md#copy-to-player) from an export to a mounted player or memory card. Existing files stay in place.
- Use [Tools](docs/guide/tools.md) to compare folders, check a library or update tags on previously exported copies. Choose what happens to the originals in [Cleanup](docs/guide/cleanup.md).
- [Automate](docs/guide/automation.md) repeat purchases, send notifications or ask a media server to scan an export.

## Docker Compose

Save this example as `compose.yaml`. The [full Compose file](compose.yaml) also lists optional mounts and environment variables.

```yaml
services:
  flacflow:
    image: ghcr.io/gianlucameloni/flacflow:0.86.0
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

Set the paths, user and group IDs, time zone and host names for your machine. Run `docker compose up -d`, then open `http://<host>:8080`. The Unraid and Portainer steps, every environment variable and the reverse proxy are in [Deploy](docs/guide/deploy.md).

## Your first export

1. In the Workspace, press *Open* on a purchase from *New purchases*, or pick a subfolder with *Browse source*.
2. Press *Apply rules…* to apply the provider rules, then fix what the grid flags.
3. Select *Export* under the title, check the preview and press *Start export*.
4. After export, open *Cleanup* if you want to move or remove the originals.

![Export preview showing source files alongside the proposed destination paths](docs/assets/export.png)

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
- [Development](docs/guide/development.md) covers local setup, tests and contributions.
- [Architecture](docs/DESIGN.md) explains how FlacFlow handles your music and stores edits.

## Versions and images

Images are published to GHCR on every release, for `linux/amd64` and `linux/arm64`. Pin an exact version in deployments (for example `ghcr.io/gianlucameloni/flacflow:0.86.0`) and update it after reading the release notes. The tags `0.86`, `0` and `latest` are also published. See [Deploy](docs/guide/deploy.md#image-and-versions).
