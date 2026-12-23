# Linux test images

Run **Rebuild CI toolchain** from Actions on `main` to publish the two amd64 images to the repository's `-ci` package on GHCR. This workflow needs permission to write packages. Rebuild after a base image, Node, uv or Playwright change and when Debian ships system updates.

The backend image contains Python 3.12 on Debian trixie, uv, ffmpeg, lame and flac. The browser image adds Node and the Chromium build selected by the Playwright version in `frontend/package-lock.json`. Both jobs install project dependencies from the checkout and run tests as uid 1001. The images contain no project code.

To inspect the expected tags locally, run this command from the repository root.

```sh
GITHUB_REPOSITORY=owner/repo GITHUB_OUTPUT=/dev/null python3 scripts/ci/toolchain.py --tags
```

The backend tag tracks the container recipe. The browser tag also tracks the locked Playwright version. Each run resolves the tags to immutable digests before starting any shards. A reusable workflow caller needs `contents: read` and `packages: read`. Only GHCR pulls use the job token.

## Fallback

Check the `toolchain` step in **Detect code changes**. Forks use the Google mirror of the Python image and install the tools at job startup. A missing manifest, a registry timeout or a package access error selects that same fallback independently for each affected image. This also covers the first run before the images exist.

If GHCR becomes unavailable after resolution, GitHub can fail while starting the job container. Set the repository Actions variable `CI_TOOLCHAIN` to `off` and rerun the workflow to force the mirror. Remove the variable once GHCR recovers. If the fallback persists after publication, check that the package grants the repository read access and that the caller passes the required permissions.
