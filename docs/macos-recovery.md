# Recover a Mac release

GitHub gets the first attempt. Run the monitor on an Apple Silicon Mac with macOS 15 or newer. It only runs while the command is open. Install the Xcode command line tools, GitHub CLI, Python 3.12, uv, Node 22, pkg-config and Ruby. Sign in with `gh auth login` using an account that can cancel Actions runs and upload release files.

Replace the version in these commands with an existing stable release, without the leading `v`.

```sh
make release-macos-check VERSION=1.2.3
make release-macos-dry-run VERSION=1.2.3
make release-macos VERSION=1.2.3
```

- **Check** verifies local tools, GitHub access and the release. It lists the Mac assets and their published digests.
- **Dry run** builds and tests locally, even while GitHub is working. It never cancels a job or uploads a file.
- **Publish** follows the exact Mac run from [Desktop release](desktop-release.md). If GitHub succeeds, the command exits. If the job spends five minutes queued without a runner, it rechecks the assignment, cancels just that run and waits for confirmation. A hosted runner acquisition failure also permits recovery. Other failures stop the command for investigation.

The local build uses a temporary clone of the tagged commit. It reuses the release ZIP after checking its digest and version or builds one from source. It exports a disposable demo album, signs the app ad hoc, mounts the DMG, verifies a copy and checks the generated Homebrew cask. Disk image creation retries twice on a busy resource. Older tags use the build script from that release.

Keep the command open until the release digests pass verification. It uploads only missing Mac files and prints the cask for review. The temporary directory is removed on exit. If a run starts during local packaging, publication stops. If an upload fails, dispatch the Mac workflow again to complete the release.

## Pull request checks

The standalone check uses the same macOS 15 ARM64 runner as Stable. During a capacity shortage, maintainers can set the repository Actions variable `CI_MACOS_RUNNER` to `macos-26` for new PR runs. Remove it to return to the default. This setting leaves release jobs on macOS 15. The local release monitor only handles published tags.
