# Open FlacFlow on your computer

Pick the ZIP for your computer from the [FlacFlow releases](https://github.com/gianlucameloni/flacflow/releases). Each contains Python, the web interface, FFmpeg, ffprobe, FLAC and LAME. You can run it offline after downloading it.

| System | Download | Open after extracting |
| --- | --- | --- |
| macOS, Apple silicon | `flacflow-macos-arm64.zip` | `FlacFlow.command` |
| Windows x64 | `flacflow-windows-x64.zip` | `Open FlacFlow.cmd` |
| Linux x86-64, Ubuntu 24.04 or compatible | `flacflow-linux-x64.zip` | `FlacFlow.desktop` |

Download the matching `.sha256` file from the same release. On macOS, run `shasum -a 256 -c flacflow-macos-arm64.zip.sha256`. On Linux, run `sha256sum -c flacflow-linux-x64.zip.sha256`. On Windows, compare the result of `Get-FileHash .\flacflow-windows-x64.zip` with the digest in the file.

Extract the entire ZIP into a user-owned folder. Open your system's launcher and press **D** to try a temporary sample library or **Enter** to open your library. Keep the terminal open while you work and press **Ctrl+C** there to stop the server. Your browser connects to the server on your own computer.

The launchers are unsigned. If your desktop declines to open a launcher, open a terminal in the extracted `FlacFlow` folder. Run `sh flacflow.sh --demo --port 0` on macOS and Linux or `.\flacflow.cmd --demo --port 0` in Windows PowerShell. Use `--help` for source and export locations and other options. The normal server uses port 8080. Choose a consistent alternative with `--port` to keep browser preferences between sessions.

### Use a dedicated window

Press **W** in the launcher menu, or open a terminal inside the extracted folder and run `sh flacflow.sh --window` on macOS and Linux or `.\flacflow.cmd --window` on Windows. Add `--demo --port 0` to try it with sample albums. Closing the window stops FlacFlow. Finish any exports before closing it. The regular launcher opens your browser.

For report or settings downloads and links that open a new tab, copy the `http://127.0.0.1:…` address from the terminal into your regular browser. Keep the desktop window open while you use that browser session. Both show the same library and server-side edits.

The helper’s source archive and license are in `desktop`. The window uses macOS WebKit, the x64 Microsoft Edge WebView2 Evergreen Runtime on Windows, or GTK 3 and WebKitGTK 4.1 on Linux. The Windows ZIP includes the WebView2 loader and its license. On Ubuntu 24.04 the runtime package is `libwebkit2gtk-4.1-0`. Use a graphical session. If the window cannot start, run the launcher without `--window`.

Keep your configuration, exports and music outside the application folder. Extract upgrades into a fresh folder.

## Sources and licenses

The top-level `LICENSE` covers FlacFlow. Its [source releases](https://github.com/gianlucameloni/flacflow/releases) include the application and packaging scripts. The audio tools' source archives, checksums, license texts and build script are in `audio/sources` and `audio/licenses`. The `notices` folder contains the Python runtime build recipe and licenses, frontend package notices and the Mutagen source. Python package licenses are included with the installed distributions in `runtime`. See `backend/uv.lock` for dependency versions, source URLs and hashes.
