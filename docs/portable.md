# Run the portable ZIP with your own tools

Use this ZIP if you want to supply uv and the audio tools. The [standalone downloads](standalone.md) include their own runtime.

Download **flacflow.zip** and **flacflow.zip.sha256** from the same [release](https://github.com/gianlucameloni/flacflow/releases). Check the SHA-256 digest before extracting the ZIP into a writable folder. Use `shasum -a 256 -c flacflow.zip.sha256` on macOS, `sha256sum -c flacflow.zip.sha256` on Linux or compare `Get-FileHash .\flacflow.zip` in PowerShell with the text file.

Before upgrading, [back up your configuration and check how to restore a compatible database](guide/settings.md#before-upgrading-or-going-back-to-an-older-version).

## Install the prerequisites

FlacFlow needs [uv](https://docs.astral.sh/uv/getting-started/installation/), `ffmpeg`, `ffprobe`, `flac` and `lame`.

- **macOS with Homebrew** — Run `brew install uv ffmpeg flac lame`.
- **Debian or Ubuntu** — Install uv separately and run `sudo apt install ffmpeg flac lame`.
- **Windows x64 (experimental)** — Install uv and the audio tools. With MSYS2 UCRT64, run `pacman -S mingw-w64-ucrt-x86_64-{ffmpeg,flac,lame}` in its Bash shell. The desktop launcher also checks the standard `C:\msys64\ucrt64\bin` location. Post-export shell hooks require macOS or Linux.

The first run needs internet access while uv downloads Python 3.12 if needed and installs the locked dependencies into the extracted folder.

## Open FlacFlow

Inside the extracted `FlacFlow` folder, open the launcher for your system.

| System | File to open |
| --- | --- |
| macOS | Double-click **FlacFlow.command** in Finder. |
| Windows | Double-click **Open FlacFlow.cmd** in Explorer. |
| Linux | Open **FlacFlow.desktop** in your file manager. If prompted to trust the extracted launcher, review it and choose **Allow Launching** or **Trust and Launch**. |

A terminal opens. Type **D** and press **Enter** to try the sample albums. For your regular library, press **Enter** at the prompt. Your regular library opens at `http://127.0.0.1:8441`. The demo chooses a free local port. Both print the URL and open your browser. Keep the terminal open while you work and press **Ctrl+C** there to stop. A normal shutdown removes the demo collection.

The regular library's `source` folder lives under `~/Library/Application Support/FlacFlow` on macOS, `%LOCALAPPDATA%\FlacFlow` on Windows, or `$XDG_DATA_HOME/flacflow` on Linux (usually `~/.local/share/flacflow`). Place each purchase in its own subfolder inside `source`. The `export` and `config` folders sit alongside it.

## Run from a terminal

If your file manager opens the launcher as text, your system blocks it, or you want different folders, open a terminal in the extracted `FlacFlow` folder. Use the same command with `--help` to see all available options.

```sh
# macOS or Linux
sh flacflow.sh --demo
sh flacflow.sh --source "$HOME/Music/Purchases" --export "$HOME/Music/FlacFlow Exports"
```

```powershell
# Windows PowerShell
.\flacflow.cmd --demo
.\flacflow.cmd --source "$HOME\Music\Purchases" --export "$HOME\Music\FlacFlow Exports"
```

If port 8441 is in use, close the other FlacFlow session or add `--port 8442` to the command. Use the same port on subsequent runs to keep your browser preferences.

If the launcher reports a missing tool, confirm that you installed it and that its folder is on `PATH`. For example, to use MSYS2 tools for the current PowerShell session, run `$env:Path = "C:\msys64\ucrt64\bin;$env:Path"` before the command. On macOS or Linux, `sh FlacFlow.command` opens the menu if the extractor discarded executable permissions.

Choose separate source and export folders. Keep music and configuration outside the extracted folder so you can unpack the next release in a fresh directory. Back up your configuration before upgrading.
