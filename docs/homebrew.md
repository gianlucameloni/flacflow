# Install FlacFlow with Homebrew

## Mac app for Apple silicon

The FlacFlow tap distributes only the [Mac app](standalone.md#mac-app). On Apple silicon with macOS 15 or later, the Cask installs FlacFlow in Applications. It downloads the same DMG as GitHub Releases. Python and the audio tools are included. Quit FlacFlow before installing or upgrading. If you already dragged a copy into Applications, move that copy out of Applications first. Leave your music and configuration folders in place.

```sh
brew tap gianlucameloni/flacflow https://github.com/gianlucameloni/flacflow.git
brew trust --cask gianlucameloni/flacflow/flacflow-desktop
brew install --cask gianlucameloni/flacflow/flacflow-desktop
```

Skip the trust command if your version of Homebrew lacks it. Trusting the Cask allows Homebrew to load the package definition. macOS still checks the app. Follow the [first launch instructions](standalone.md#mac-app) if Gatekeeper asks for approval. The app has an ad hoc signature and no Apple notarization.

Run `brew update` and then `brew upgrade --cask gianlucameloni/flacflow/flacflow-desktop` to update. The tap may trail GitHub Releases while the new checksum is verified. Run `brew uninstall --cask gianlucameloni/flacflow/flacflow-desktop` to remove the app. Your purchases, exports and configuration stay on disk.

## Move from the command-line formula

The tap no longer offers the `flacflow` formula or its `--HEAD` build. If you already use the command-line launcher, choose how you want to run FlacFlow before removing it.

Finish any exports, [back up your configuration](guide/settings.md#before-upgrading-or-going-back-to-an-older-version) and export your settings as JSON. Stop the launcher with Ctrl+C.

- **Mac app.** To switch, install the Cask above and choose your purchase and export folders. The app creates a separate database for each pair of folders. Review the JSON import preview before applying your settings. The JSON does not transfer your workspace or history.
- **Command line.** Download the [Apple silicon ZIP](standalone.md#zip-downloads) or use the [portable ZIP](portable.md) with your own tools. Keep your existing folder arguments, including any custom `--config` path. Update scripts that call `flacflow` to run `sh /path/to/FlacFlow/flacflow.sh` with those arguments.

Check your folders and settings in the new installation. When you no longer need the old launcher, run `brew uninstall --formula flacflow`. Keep your music and configuration folders.
