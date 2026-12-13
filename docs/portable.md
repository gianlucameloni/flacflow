# Run FlacFlow from a release ZIP

Download **flacflow.zip** and **flacflow.zip.sha256** from the same
[release](https://github.com/gianlucameloni/flacflow/releases).
Check the SHA-256 digest before extracting the ZIP into a writable folder.
Use `shasum -a 256 -c flacflow.zip.sha256` on macOS, `sha256sum -c flacflow.zip.sha256`
on Linux or compare `Get-FileHash .\flacflow.zip` in PowerShell with the text file.

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and the
audio tools. Make sure your terminal can find `ffmpeg`, `ffprobe`, `flac` and `lame`.

- macOS with Homebrew — `brew install uv ffmpeg flac lame`
- Debian or Ubuntu — install uv separately and run `sudo apt install ffmpeg flac lame`
- Windows x64 (experimental) — install uv and the audio tools. With MSYS2 UCRT64,
  use `pacman -S mingw-w64-ucrt-x86_64-{ffmpeg,flac,lame}` in its Bash shell.
  In PowerShell, add the tools for this session with
  `$env:Path = "C:\msys64\ucrt64\bin;$env:Path"` if you used the default location.
  Post-export shell hooks require macOS or Linux.

Open a terminal in the extracted FlacFlow folder. Pick the command for your system.

```sh
# macOS or Linux
sh flacflow.sh --demo
```

```powershell
# Windows
.\flacflow.cmd --demo
```

The first run needs internet access. uv downloads Python 3.12 if needed and installs
the locked dependencies in the extracted folder. The browser opens on this computer.
Press Ctrl+C in the terminal to stop. A normal shutdown removes the demo collection.

For real purchases, replace `--demo` with `--source "path to purchases" --export "path for copies"`.
Choose separate folders. Put each purchase in its own subfolder inside the source.
Keep your music and configuration outside the extracted folder so you can unpack
the next release in a fresh directory. Back up your configuration before upgrading.
