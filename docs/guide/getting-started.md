# Getting started

Start with one album. You’ll check its tags, preview the filenames and export a copy. This guide uses the English button names. To change the interface language, open [Settings › System › Language](settings.md#interface-language).

## Before the first run

**On your computer**, start with the [standalone build](../standalone.md) for your system. Open the ZIP launcher and enter `D`, or start the command-line launcher with `--demo --port 0`, to practice on sample albums. The launcher opens your browser and prints the address in the terminal. Press Ctrl+C to stop the demo and discard its files, including any exports. To use a dedicated window, enter `W` in the standalone ZIP launcher.

**On a server**, [mount the purchase, export and configuration folders](deploy.md#volumes). Open the server’s address in your browser, for example `http://<server>:8080`. The paths you see inside FlacFlow belong to the container.

In an empty Workspace, *Your first export* shows the source path and the destinations that are on. The *Standard* profile makes FLAC and MP3 copies. Choose *Edit export profiles* to change a destination or [create another profile](export.md#export-profiles-and-encoder-profiles). *Hide setup guide* remembers your choice in this browser. Use *Show setup guide* to reopen it.

## The main path

1. **Open an album.** Choose *Open* next to a purchase in *New purchases* or select a subfolder under *Browse source*. In the demo, try `Acquisti/Bandcamp/Glass Harbor - Tidal Maps`. The four tracks have inconsistent tags and the folder contains a separate cover image.
2. **Check the suggested edits.** Choose *Apply rules…* and check the provider next to the album. Read the proposed changes before choosing *Apply*. If the shop is wrong, choose another provider and review the new preview. See [Provider rules](rules.md#initial-providers-and-common-rules).
3. **Review the tracks.** Open the album to correct a title, compare the cover or edit several tracks in the [tag grid](workspace.md#tag-grid). With several albums open, use *All tracks* to work across them. Check the [album status](workspace.md#status-of-an-album) for decisions that still need your attention.
4. **Export the copies.** Choose *Export* under the title. Check the destinations and filenames. If a target already exists, review the conflict before you choose what to keep. Press *Start export* and check the [verification results](export.md#post-export-verification).
5. **Decide what to do with the originals.** After a successful export, open [Cleanup](cleanup.md). Choose *Remove from workspace* to leave the source files in place. Choose *Archive originals* to move them or keep a copy in both places. Deleting removes the source files from disk. Check the selected albums before confirming.

## How it works

Edits stay in the workspace database. You can restart FlacFlow and pick up where you left off. Closing the workspace discards its edits and undo history. Opening the same folder again reads the original files.

For a record of past runs, open [Tools › Export history](export.md#export-history). The [destination check](quality.md#destination-check) looks at the files currently on disk, so it can also flag an album you copied there yourself.

## Navigation and jobs

Use *Albums and tags*, *Export* and *Cleanup* to move between steps. An amber dot on *Export* means you changed tags after the last export. If *Cleanup* is unavailable, hover over it to see why. Jobs in progress appear below the header, where you can stop them.

Press `?` for keyboard shortcuts. To find an action by name, press `Ctrl+K` or `⌘K` on macOS. While editing, use *Undo* or *Redo* to step through changes. Check the export preview again after an edit.

## See also

[Opening ZIP files and other formats](workspace.md#opening-purchases) · [Export templates](templates.md) · [Automation](automation.md)
