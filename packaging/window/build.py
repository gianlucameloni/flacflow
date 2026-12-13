"""Build the optional platform webview helper with the native C++ compiler."""
import argparse
import hashlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path


def fetch(url, digest, path):
    subprocess.run(["curl", "-fsSL", "--retry", "4", url, "-o", str(path)], check=True)
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            sys.exit(f"SHA256 mismatch for {path.name}")


def build(output, work):
    output.mkdir(parents=True, exist_ok=True)
    source = output / "webview-0.12.0.tar.gz"
    fetch("https://codeload.github.com/webview/webview/tar.gz/refs/tags/0.12.0",
          "e2c8d0bed3fcd13e624074448b7d3b1d0b0d03546a15839f17ee0013f2cba1db", source)
    with tarfile.open(source) as archive:
        archive.extractall(work, filter="data")
    library = work / "webview-0.12.0"
    shutil.copyfile(library / "LICENSE", output / "LICENSE.webview")
    include = library / "core/include"
    cpp = Path(__file__).with_name("window.cc").resolve()
    executable = output / "flacflow-window"
    if sys.platform == "win32":
        # The official loader honors WEBVIEW2_USER_DATA_FOLDER, including during disposable demos.
        sdk = work / "sdk.zip"
        fetch("https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/1.0.1150.38/microsoft.web.webview2.1.0.1150.38.nupkg",
              "921c004bd1764b585496b2eb3eec0a59a9a98e698246f1d9a3f1c08d1d84ebd5", sdk)
        with zipfile.ZipFile(sdk) as archive:
            for name in archive.namelist():
                if name.startswith("build/native/include/"):
                    archive.extract(name, work)
            (output / "WebView2Loader.dll").write_bytes(archive.read("runtimes/win-x64/native/WebView2Loader.dll"))
            (output / "LICENSE.WebView2").write_bytes(archive.read("LICENSE.txt"))
        libs = ["advapi32", "ole32", "shell32", "shlwapi", "user32", "version"]
        cmd = ["cl", "/nologo", "/std:c++17", "/O2", "/EHsc", "/MT", "/DWEBVIEW_MSWEBVIEW2_BUILTIN_IMPL=0",
               "/DWEBVIEW_MSWEBVIEW2_EXPLICIT_LINK=1", f"/I{include}", f"/I{work / 'build/native/include'}",
               f"/Fe{executable}.exe", cpp, *(lib + ".lib" for lib in libs)]
    else:
        libs = (["-framework", "WebKit"] if sys.platform == "darwin" else
                subprocess.check_output(["pkg-config", "--cflags", "--libs", "gtk+-3.0", "webkit2gtk-4.1"], text=True).split())
        cmd = ["c++", "-std=c++17", "-O2", "-I", include, cpp, "-o", executable, *libs]
    subprocess.run(cmd, check=True, cwd=work)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    with tempfile.TemporaryDirectory() as work:
        build(parser.parse_args().output.resolve(), Path(work))
