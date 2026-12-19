# Install FlacFlow with Homebrew

## Mac app for Apple silicon

On macOS 15 or later, the Cask installs the [Mac app](standalone.md#mac-app) in Applications. It downloads the same DMG as GitHub Releases. Python and the audio tools are included. Quit FlacFlow before installing or upgrading. If you already dragged a copy into Applications, move that copy out of Applications first. Leave your music and configuration folders in place.

```sh
brew tap gianlucameloni/flacflow https://github.com/gianlucameloni/flacflow.git
brew trust --cask gianlucameloni/flacflow/flacflow-desktop
brew install --cask gianlucameloni/flacflow/flacflow-desktop
```

Skip the trust command if your version of Homebrew lacks it. Trusting the Cask allows Homebrew to load the package definition. macOS still checks the app. Follow the [first launch instructions](standalone.md#mac-app) if Gatekeeper asks for approval. The app has an ad hoc signature and no Apple notarization.

Run `brew update` and then `brew upgrade --cask gianlucameloni/flacflow/flacflow-desktop` to update. The tap may trail GitHub Releases while the new checksum is verified. Run `brew uninstall --cask gianlucameloni/flacflow/flacflow-desktop` to remove the app. Your purchases, exports and configuration stay on disk.

## Command-line formula

On macOS, the formula installs a stable release with the interface already built. On first launch, uv downloads the locked Python dependencies into `~/Library/Caches/FlacFlow`. This step requires internet access.

```sh
brew tap gianlucameloni/flacflow https://github.com/gianlucameloni/flacflow.git
brew trust --formula gianlucameloni/flacflow/flacflow
brew install gianlucameloni/flacflow/flacflow
```

If your Homebrew version has no `brew trust` command, skip that line.

Before upgrading, [back up your configuration and check how to restore a compatible database](guide/settings.md#before-upgrading-or-going-back-to-an-older-version).

## Try the demo

```sh
flacflow --demo
```

FlacFlow opens a browser window and generates sample albums in a temporary directory. In **Workspace → Browse source**, open `Acquisti/Bandcamp/Glass Harbor - Tidal Maps`. Press Ctrl+C in the terminal to stop FlacFlow and remove the demo directory.

## Open your purchases

Point FlacFlow at the folder where you keep your purchases and a separate folder for exports.

```sh
flacflow --source "$HOME/Music/Purchases" --export "$HOME/Music/FlacFlow Exports"
```

The source folder must already exist. By default FlacFlow serves the interface at `http://127.0.0.1:8441`. Use `--port 8442` to choose another port or `--no-browser` to open the URL yourself. Pass `--window` to open a dedicated macOS WebKit desktop window instead of a browser tab (closing the window stops FlacFlow; see [Use a dedicated window](standalone.md#use-a-dedicated-window)). Your settings and workspace database live under `~/Library/Application Support/FlacFlow/config`. Use `flacflow --help` for all launcher options.

## Updates

Run `brew update` and then `brew upgrade gianlucameloni/flacflow/flacflow` to get the release pinned in the tap. It can take a little while for the tap to catch up with GitHub Releases.

To try development builds, use `brew install --HEAD gianlucameloni/flacflow/flacflow` at installation time. This builds the interface from the current `main` branch with Node.js. To pick up later changes, run `brew upgrade --fetch-HEAD gianlucameloni/flacflow/flacflow`.
