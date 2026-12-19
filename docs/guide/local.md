# Run FlacFlow from source

For a prebuilt installation, see the [standalone downloads](../standalone.md). To run a source checkout on macOS, Linux or Windows, install Python 3.12, uv, Node.js 22 with npm, FFmpeg (including `ffprobe`), FLAC and LAME. Put their executables on your `PATH`.

From the top of the checkout, build the interface once and start FlacFlow. Replace the source and export paths with your own.

```sh
(cd frontend && npm ci && npm run build)
uv run --frozen --project backend python -m flacflow \
  --source "$HOME/Music/Purchases" --export "$HOME/Music/FlacFlow Exports"
```

In Windows PowerShell, run these commands from the checkout. Use your own purchase and export folders.

```powershell
Push-Location frontend
npm ci
npm run build
Pop-Location
uv run --frozen --project backend python -m flacflow --source "$HOME\Music\Purchases" --export "$HOME\Music\FlacFlow Exports"
```

Post-export scripts in the `hooks` folder require macOS or Linux.

The source folder must already exist. Choose a separate folder for exports. FlacFlow serves the interface at `http://127.0.0.1:8441` and opens your browser when it’s ready. Use `--no-browser` to open the URL yourself or `--port 8442` if another application uses port 8441. Keep the terminal open while you work and press Ctrl+C there to stop.

Before upgrading, [back up your configuration and check how to restore a compatible database](settings.md#before-upgrading-or-going-back-to-an-older-version).

## Open a dedicated desktop window

The standalone release and Homebrew formula include the native helper. In a source checkout, build it once with `python3 packaging/window/build.py desktop`, then add `--window` to your normal launch command. On macOS use the Xcode command line tools. On Linux use a C++17 compiler, pkg-config, GTK 3 and WebKitGTK 4.1 development files. On Windows run the build with Python 3.12 from an x64 Visual Studio developer prompt. The helper uses the installed system webview and downloads verified build inputs during compilation.

Closing the window stops the server. You can combine `--window` with `--demo --port 0` for a disposable session. See the [standalone guide](../standalone.md#use-a-dedicated-window) for runtime requirements.

## Where your files go

The [Mac app](../standalone.md#mac-app) stores each pair of folders separately under `~/Library/Application Support/FlacFlow/Desktop/`. The rest of this section describes the command-line launchers.

On macOS the default data folder is `~/Library/Application Support/FlacFlow`. On Windows it is `%LOCALAPPDATA%\FlacFlow`. On Linux it is `$XDG_DATA_HOME/flacflow`, falling back to `~/.local/share/flacflow`. The `config` subfolder holds the database, settings and cache. Use `--config DIR` to choose another location.

If you omit `--source` or `--export`, FlacFlow creates `source` or `export` in the data folder. Place purchases in `source`, or pass the same `--source` and `--export` paths each time you launch. The export profile puts FLAC and MP3 files in separate subfolders. Tag edits stay in the database until you export. The **Delete sources** cleanup action deletes the selected originals after confirmation.

Open **Workspace → Browse source** to load a purchase, then follow [Getting started](getting-started.md#the-main-path) for the first export. Run `python -m flacflow --help` in the project environment for all launcher options.

## Add a second export folder

To keep your usual export folder and also write to a mounted card, plug it in first.
Create a dedicated music folder on the card. Add the option below to your usual
launch command, substituting the actual path.

```sh
--extra-export-root "/Volumes/PLAYER/Music"
```

On Windows the path might be `"E:\Music"`. Choose a folder separate from the
source, export and configuration folders. This gives export profiles and folder
tools access to that folder for the current session. It leaves the default export
locations unchanged. Stop FlacFlow before ejecting the card. To use another card,
restart the launcher with its path. Demo mode only uses its own temporary folders.

## Try the sample albums

After building the interface, start a demo from the checkout.

```sh
uv run --frozen --project backend python -m flacflow --demo
```

In **Workspace → Browse source**, open `Acquisti/Bandcamp/Glass Harbor - Tidal Maps`. Its four tracks have mixed tag spellings and a separate `cover.jpg`. Preview the rules and export the album to see how FlacFlow handles both.

The demo generates audio, saves edits and writes exports in a new temporary folder. Press Ctrl+C in the terminal to stop FlacFlow and remove that folder, including any exports. Each demo starts with a fresh library. Use `--port 8442` if you already have FlacFlow open on port 8441.
