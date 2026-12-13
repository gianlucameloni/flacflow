# /// script
# requires-python = ">=3.11"
# dependencies = ["markdown==3.8.2"]
# ///
"""Render the existing guides into a static site and check internal links."""
import re
import shutil
import sys
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from markdown import Markdown

docs = Path(__file__).resolve().parents[1]
output = Path(sys.argv[1])
output.mkdir(parents=True, exist_ok=True)
repo = "https://github.com/gianlucameloni/flacflow"
shutil.copytree(docs / "assets", output / "assets", dirs_exist_ok=True)
shutil.copyfile(docs / "site/style.css", output / "style.css")
guides = {}
install = {"standalone": "Standalone downloads", "deploy": "Docker", "unraid": "Unraid", "homebrew": "Homebrew",
           "portable": "Portable ZIP", "local": "From source"}
# Only the public chapters listed here are published, in reading order.
chapters = (
    "guide/getting-started", "guide/workspace", "guide/rules", "guide/templates",
    "guide/export", "guide/destinations", "guide/cleanup", "guide/quality",
    "guide/tools", "guide/automation", "guide/settings", "guide/deploy",
    "unraid", "standalone", "homebrew", "portable", "guide/local", "guide/development",
)
paths = [docs / f"{chapter}.md" for chapter in chapters]
page_names = {path.resolve(): f"{path.stem}.html" for path in paths}


def chapter_link(match, source):
    url = urlsplit(match[1])
    if url.scheme or url.netloc or not url.path:
        return match[0]
    page = page_names.get((source.parent / url.path).resolve())
    if page is None:
        return match[0]
    return f'href="{url._replace(path=page).geturl()}"'


for path in paths:
    md = Markdown(extensions=["tables", "fenced_code", "toc"])
    body = md.convert(path.read_text(encoding="utf-8"))
    body = re.sub(r'href="([^"]+)"', lambda match: chapter_link(match, path), body)
    base = "docs/" if path.parent.name == "guide" else ""
    body = body.replace('href="../', f'href="{repo}/blob/main/{base}')
    title = md.toc_tokens[0]["name"]
    guides[path.stem] = title, body, md.toc


def render(name, title, content):
    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)} | FlacFlow</title>
<link rel="icon" href="assets/flacflow.svg"><link rel="stylesheet" href="style.css"></head>
<body><a class="skip" href="#content">Skip to content</a>
<header><a class="brand" href="index.html"><img src="assets/flacflow.svg" alt="" width="34">FlacFlow</a>
<a href="getting-started.html">Guide</a><a href="{repo}">GitHub ↗</a></header>
<main id="content">{content}</main>
<footer><a href="{repo}/releases">Release notes</a><a href="{repo}/issues">Report a problem</a></footer>
</body></html>"""
    (output / f"{name}.html").write_text(html, encoding="utf-8")
    return html


options = "".join(f'<a href="{key}.html">{label}</a>' for key, label in install.items()
                  if key in guides)
home = (docs / "site/home.html").read_text(encoding="utf-8")
pages = {"index.html": render("index", "Prepare albums for your library",
                              home.replace("<!-- install -->", options))}
for key, (title, body, toc) in guides.items():
    links = "".join(
        f'<a href="{slug}.html"' + (' aria-current="page"' if slug == key else "")
        + f'>{label}</a>' for slug, (label, _, _) in guides.items()
    )
    content = f"""<div class="guide"><nav aria-label="Guides">{links}</nav>
    <details class="chapters"><summary>All guides</summary><nav aria-label="Guides">{links}</nav></details>
    <article><details><summary>On this page</summary>{toc}</details>{body}</article></div>"""
    pages[key + ".html"] = render(key, title, content)

for name, html in pages.items():
    for link in re.findall(r'(?:href|src)="([^"]+)"', html):
        url = urlsplit(link)
        if link.startswith(f"{repo}/blob/main/"):
            source = docs.parent / link.split("/blob/main/", 1)[1].split("#")[0]
            if not source.is_file():
                sys.exit(f"Missing repository file in {name}: {link}")
        if url.scheme:
            continue
        target = url.path or name
        if not (output / target).is_file() or (
            url.fragment and f'id="{url.fragment}"' not in pages.get(target, "")
        ):
            sys.exit(f"Broken link in {name}: {link}")
print(f"Verified {len(pages)} pages")
