# Open FlacFlow on your computer

## Mac app

On Apple silicon with macOS 15 or later, [install with Homebrew](homebrew.md#mac-app-for-apple-silicon) or download the [DMG](https://github.com/gianlucameloni/flacflow/releases/latest/download/FlacFlow-macos-arm64.dmg) and its [SHA-256 checksum](https://github.com/gianlucameloni/flacflow/releases/latest/download/FlacFlow-macos-arm64.dmg.sha256). Both appear after the Mac build finishes. To check the download, run `shasum -a 256 -c FlacFlow-macos-arm64.dmg.sha256` in the folder containing both files.

1. Open the DMG, drag **FlacFlow** to **Applications**, eject the disk image and open the installed copy.
2. FlacFlow has an ad hoc signature and no Apple notarization. If macOS cannot verify the developer, check where you downloaded the app. If you trust the copy, follow [Apple’s instructions](https://support.apple.com/102445) for **System Settings → Privacy & Security → Open Anyway**. Stop if macOS reports damage or malware. A managed Mac may prevent opening the app.
3. Choose **Try demo** for temporary albums. Quitting discards all demo files, including exports. For your own music, select **Purchases** and a separate writable **Exports** folder. You can also choose a **Reference** library for read-only comparisons. Keep all three folders separate. Check the paths and click **Continue**. The app remembers your choices. Changing or removing the reference keeps the same workspace. Grant access to the selected folders when prompted.
4. Review the export preview before writing any files. Wait for jobs to finish before quitting. To switch folders, quit and launch again.

When you start a track, click the waveform in the Mac menu bar to see what’s playing, pause, skip tracks or open the album. The icon stays visible while paused and disappears when you close the player. To hide it, turn off **FlacFlow → Show Now Playing in Menu Bar**.

The app includes Python and the audio tools. It opens a local WebKit window and uses port 8441 on this Mac for your library. Quit other launchers using that port first. Each pair of paths gets its own database under `~/Library/Application Support/FlacFlow/Desktop/<identifier>` and separate WebKit preferences. Selecting the original pair reopens that workspace. The ZIP launcher uses a separate configuration. If you previously used the Homebrew formula, see [Move from the command-line formula](homebrew.md#move-from-the-command-line-formula). To transfer settings, export the JSON from the first installation and review the import preview in the second.

Before upgrading, [back up your configuration](guide/settings.md#before-upgrading-or-going-back-to-an-older-version). Quit the app, then replace it in Applications. You may need to approve the updated copy again. Removing the app preserves your configuration, purchases and exports.

## ZIP downloads

Pick the ZIP for your computer from the [FlacFlow releases](https://github.com/gianlucameloni/flacflow/releases). Each contains Python, the web interface, FFmpeg, ffprobe, FLAC and LAME. You can run it offline after downloading it.

- **macOS on Apple silicon** · [Download ZIP](https://github.com/gianlucameloni/flacflow/releases/latest/download/flacflow-macos-arm64.zip) · [SHA-256](https://github.com/gianlucameloni/flacflow/releases/latest/download/flacflow-macos-arm64.zip.sha256). After extracting, run `FlacFlow.command`.
- **Windows x64** · [Download ZIP](https://github.com/gianlucameloni/flacflow/releases/latest/download/flacflow-windows-x64.zip) · [SHA-256](https://github.com/gianlucameloni/flacflow/releases/latest/download/flacflow-windows-x64.zip.sha256). After extracting, run `Open FlacFlow.cmd`.
- **Linux x86-64 (Ubuntu 24.04 or compatible)** · [Download ZIP](https://github.com/gianlucameloni/flacflow/releases/latest/download/flacflow-linux-x64.zip) · [SHA-256](https://github.com/gianlucameloni/flacflow/releases/latest/download/flacflow-linux-x64.zip.sha256). After extracting, run `FlacFlow.desktop`.

Download the matching `.sha256` file from the same release. On macOS, run `shasum -a 256 -c flacflow-macos-arm64.zip.sha256`. On Linux, run `sha256sum -c flacflow-linux-x64.zip.sha256`. On Windows, compare the result of `Get-FileHash .\flacflow-windows-x64.zip` with the digest in the file.

Extract the entire ZIP into a user-owned folder. Open your system's launcher and press **D** to try a temporary sample library or **Enter** to open your library. Keep the terminal open while you work and press **Ctrl+C** there to stop the server. Your browser connects to the server on your own computer.

The launchers are unsigned. If your desktop declines to open a launcher, open a terminal in the extracted `FlacFlow` folder. Run `sh flacflow.sh --demo --port 0` on macOS and Linux or `.\flacflow.cmd --demo --port 0` in Windows PowerShell. Use `--help` for source and export locations and other options. The normal server uses port 8441. Choose a consistent alternative with `--port` to keep browser preferences between sessions.

Before upgrading, [back up your configuration and check how to restore a compatible database](guide/settings.md#before-upgrading-or-going-back-to-an-older-version).

## Use a dedicated window

Press **W** in the launcher menu, or open a terminal inside the extracted folder and run `sh flacflow.sh --window` on macOS and Linux or `.\flacflow.cmd --window` on Windows. Add `--demo --port 0` to try it with sample albums. Closing the window stops FlacFlow. Finish any exports before closing it. The regular launcher opens your browser.

For report or settings downloads and links that open a new tab, copy the `http://127.0.0.1:…` address from the terminal into your regular browser. Keep the desktop window open while you use that browser session. Both show the same library and server-side edits.

The optional flags `--archive DIR` and `--reference DIR` select existing archive and read-only comparison folders. Use separate directories outside the source, export and configuration folders. If a folder is unmounted or replaced, restart FlacFlow to recognize the new location. These flags are unavailable in demo mode.

The helper’s source archive and license are in `desktop`. The window uses macOS WebKit, the x64 Microsoft Edge WebView2 Evergreen Runtime on Windows, or GTK 3 and WebKitGTK 4.1 on Linux. The Windows ZIP includes the WebView2 loader and its license. On Ubuntu 24.04 the runtime package is `libwebkit2gtk-4.1-0`. Use a graphical session. If the window cannot start, run the launcher without `--window`.

Keep your configuration, exports and music outside the application folder. Extract upgrades into a fresh folder.

## Run the Linux AppImage

Download [flacflow-x86_64.AppImage](https://github.com/gianlucameloni/flacflow/releases/latest/download/flacflow-x86_64.AppImage) and its [matching checksum](https://github.com/gianlucameloni/flacflow/releases/latest/download/flacflow-x86_64.AppImage.sha256) on an x86-64 Linux system compatible with Ubuntu 24.04. Open a terminal in the download folder.

```sh
sha256sum -c flacflow-x86_64.AppImage.sha256
chmod +x flacflow-x86_64.AppImage
./flacflow-x86_64.AppImage --demo --port 0
```

Open the file or run it without arguments to use your own library. On a system where FUSE mounting is unavailable, use `./flacflow-x86_64.AppImage --appimage-extract-and-run` with the same options. The AppImage includes its runtime's source and license in `FlacFlow/notices`.

## Install on Windows with Scoop

If you use Scoop, install the x64 standalone build from the project's release manifest in PowerShell.

```powershell
scoop install https://github.com/gianlucameloni/flacflow/releases/latest/download/flacflow.json
flacflow --demo --port 0
```

You can also open **FlacFlow** from the Start menu. Scoop verifies the ZIP against the SHA-256 digest in the manifest. Each release hosts its own manifest. To install a specific version, use its `releases/download/vX.Y.Z/flacflow.json` URL.

## Sources and licenses

The top-level `LICENSE` covers FlacFlow. Its [source releases](https://github.com/gianlucameloni/flacflow/releases) include the application and packaging scripts. The audio tools' source archives, checksums, license texts and build script are in `audio/sources` and `audio/licenses`. The `notices` folder contains the Python runtime build recipe and licenses, frontend package notices and the Mutagen source. Python package licenses are included with the installed distributions in `runtime`. See `backend/uv.lock` for dependency versions, source URLs and hashes.
