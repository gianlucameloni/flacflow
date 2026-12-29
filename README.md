# <img src="docs/assets/flacflow.svg" width="32" alt=""> FlacFlow

Clean up album tags and covers before you add a purchase to your music library. Run FlacFlow on your computer or a home server and open it in your browser. It works with downloads from Bandcamp, OTOTOY, Qobuz and HDtracks, as well as folders of your own.

Edits stay in a local database. You can compare the original filenames with the proposed ones, then export a FLAC copy for your library and a smaller copy for your phone in one pass. The originals stay where they are unless you choose to move or delete them during cleanup.

![Seven albums in the workspace, four ready to export and three awaiting a decision](docs/assets/workspace.png)

## Try FlacFlow

[Install standalone FlacFlow](docs/standalone.md) to try it on your computer. The standalone downloads include Python and the audio tools. On Apple silicon, [install the Mac app](docs/standalone.md#mac-app) and choose **Try demo**. For a ZIP, open the launcher and enter `D` for the demo, or pass `--demo --port 0` to a command-line launcher. Press Ctrl+C in the terminal to stop the demo and discard its sample library and exports.

To open a dedicated desktop window, enter `W` in the standalone ZIP launcher or pass `--window`. Closing the window stops FlacFlow.

| Where you want to run it | How to get started |
| --- | --- |
| macOS | Install the Mac app for Apple silicon via [DMG](docs/standalone.md#mac-app) or [Homebrew Cask](docs/homebrew.md). For the command line, use the [standalone ZIP](docs/standalone.md#zip-downloads). |
| Windows x64 | [Standalone ZIP or Scoop](docs/standalone.md#install-on-windows-with-scoop). |
| Linux x86-64 | [Standalone ZIP or AppImage](docs/standalone.md#run-the-linux-appimage) for Ubuntu 24.04 or compatible systems. |
| Home server | [Docker Compose](#docker-compose) or the [Unraid template](docs/unraid.md). |
| Your own runtime and audio tools | [Portable release ZIP](docs/portable.md) or [build from source](docs/guide/local.md). |

The [online guide](https://gianlucameloni.github.io/flacflow/) walks through the first purchase and explains how to set up each destination.

## What you can do

- Open [folders or ZIP downloads](docs/guide/workspace.md#opening-purchases), including ALAC, WAV, AIFF and DSD sources. Split a [single-image FLAC using its CUE sheet](docs/guide/workspace.md#cue-sheets-with-one-flac-image) and keep both originals.
- Fix recurring tag issues with [provider rules](docs/guide/rules.md) or edit tracks in the [tag grid](docs/guide/workspace.md#tag-grid). Save [column layouts](docs/guide/workspace.md#column-layouts), revisit [earlier edits](docs/guide/workspace.md#edit-timeline), and use `Ctrl+K` or `⌘K` to [find a command](docs/guide/workspace.md#command-palette). You can also [look up lyrics](docs/guide/workspace.md#lyrics), [compare cover artwork](docs/guide/quality.md#find-a-better-cover), and [check tags against an online release](docs/guide/workspace.md#compare-online-editions).
- [Check tag coverage](docs/guide/workspace.md#tag-coverage-and-online-fill) across a purchase, look up missing fields in bulk and review suggested changes before applying them.
- Download an [album quality report](docs/guide/quality.md#album-quality-report) with integrity, spectral findings, dynamic range, true peak and clipping. Compare [two editions in the same workspace](docs/guide/quality.md#compare-two-editions).
- Choose a [starter export profile](docs/guide/export.md#starter-profiles), choose a [folder layout](docs/guide/templates.md#ready-made-naming-templates) and check the preview. Export to FLAC, MP3, Opus, AAC, ALAC or reduced-resolution FLAC. [Verify the output](docs/guide/export.md#post-export-verification) or [recover missing files from an interrupted run](docs/guide/export.md#recovering-a-partial-export).
- [Copy missing tracks](docs/guide/tools.md#copy-to-player) to a mounted player or memory card, or choose albums and playlists. You can opt in to updates of copies that FlacFlow previously verified. On macOS exFAT, you can copy new tracks and leave existing ones in place.
- [Index your music folders](docs/guide/tools.md#library), play albums and check new purchases against your collection.
- Match references [by sound](docs/guide/tools.md#compare), [find identical decoded audio](docs/guide/tools.md#folder-check), or [schedule folder checks](docs/guide/tools.md#scheduled-folder-check). Use [Apply structure and tags](docs/guide/tools.md#apply-structure-and-tags) to bring previously exported libraries up to date.
- [Automate](docs/guide/automation.md) repeat purchases, send notifications or ask a media server to scan an export. Choose what happens to your originals in [Cleanup](docs/guide/cleanup.md).

## Docker Compose

Save this example as `compose.yaml`. The [full Compose file](compose.yaml) also lists optional mounts and environment variables.

```yaml
services:
  flacflow:
    image: ghcr.io/gianlucameloni/flacflow:0.210.2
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
      - /mnt/user/Music/Purchases:/source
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

![Export preview with one row per track and the planned FLAC and MP3 files side by side](docs/assets/export.png)

The full walk-through is in [Getting started](docs/guide/getting-started.md).

You can [restore the default settings](docs/guide/settings.md#restore-defaults) from any installation. Review the changes before confirming.

## Security

- FlacFlow has no built-in authentication. Anyone who can reach the server port can read and delete mounted files. Keep server deployments on your LAN, behind a VPN or behind a reverse proxy that requires authentication.
- Always set `FLACFLOW_ALLOWED_HOSTS` to the names and IPs you use to open the interface. It protects against DNS rebinding.
- The local launcher listens only on your computer. For server deployments, see the [reverse proxy example](docs/guide/deploy.md#reverse-proxy-caddy).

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

For regular use, pin a Stable image such as `ghcr.io/gianlucameloni/flacflow:0.210.2`. Read the release notes before upgrading. The tags `0.210`, `0` and `latest` follow Stable releases. Open [Settings › System › Information](docs/guide/settings.md#check-for-updates) to check for a release on GitHub.

To test a change before release, use `edge` with a separate configuration folder. Both channels support Linux on x86-64 and ARM64. See [Deploy](docs/guide/deploy.md#image-and-versions) for revision tags, backups and rollback.
