# Preview the site

From the repository root, run `uv run --script docs/site/build.py _site` and
`python3 -m http.server 8000 --bind 127.0.0.1 --directory _site`.
Open http://127.0.0.1:8000. The build checks local links and section anchors.

To publish, choose GitHub Actions under Settings → Pages, set the repository
variable `PUBLISH_GUIDE` to `true` and run the Guide workflow on main.
Subsequent changes to docs on main rebuild the site automatically.
