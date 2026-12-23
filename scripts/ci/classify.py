"""Plan CI from a Git diff. Unknown changes run the complete test suite."""

import argparse
import os
import re
import subprocess


def app_input(path):
    return (
        path.startswith(("backend/flacflow/", "container/"))
        or path.startswith("frontend/")
        and not path.startswith(("frontend/tests/", "frontend/e2e/"))
        or path
        in {
            "backend/pyproject.toml",
            "backend/uv.lock",
            "Containerfile",
            ".dockerignore",
            ".containerignore",
        }
    )


def scope(path):
    if path.startswith(("scripts/ci/", ".github/workflows/")):
        return "all"
    if (
        path.endswith(".md")
        or path == "compose.yaml"
        or path.startswith("docs/assets/")
        and path.endswith((".png", ".jpg", ".webp"))
    ):
        return "docs"
    if path.startswith("frontend/tests/"):
        return "unit"
    if path.startswith("frontend/e2e/"):
        return "ui"
    if path.startswith("backend/tests/"):
        return "pytest"
    if path in {"frontend/src/i18n/en.ts", "frontend/src/i18n/it.ts"}:
        return "language"
    if re.fullmatch(
        r"backend/flacflow/core/library_(browse|discovery|stats)\.py", path
    ):
        return "library"
    if re.fullmatch(
        r"frontend/src/(pages/(AlbumPage|LibraryPage)\.tsx|pages/library\.css|components/(SharedLibrary|[Ll]ibrary)\w*\.(tsx?|css))",
        path,
    ):
        return "library"
    if re.fullmatch(r"frontend/src/components/Player\w*\.tsx", path):
        return "player"
    if re.fullmatch(
        r"frontend/src/(grid/\w+\.ts|components/(ColumnOrder|GridLayouts|TrackGrid|TrackWorkbench)\.tsx)",
        path,
    ):
        return "grid"
    if path.startswith("frontend/src/components/normalize/"):
        return "normalization"
    if path in {"frontend/src/index.css", "frontend/src/themes.css"}:
        return "ui"
    return "all"


def classify(paths, full=False):
    groups = {scope(path) for path in paths} - {"docs"}
    macos = (
        full
        or not paths
        or any(
            p.startswith("packaging/")
            or p
            in {
                "backend/pyproject.toml",
                "backend/uv.lock",
                "backend/flacflow/__main__.py",
                "frontend/package.json",
                "frontend/package-lock.json",
                "scripts/make_samples.py",
            }
            or re.fullmatch(r"\.github/workflows/(standalone|desktop)\.ya?ml", p)
            for p in paths
        )
    )
    full = full or not paths or "all" in groups
    return {
        "code": full or bool(groups),
        "app": not paths or any(map(app_input, paths)),
        "backend": full
        or "language" in groups
        or any(p.startswith("backend/") and scope(p) != "docs" for p in paths),
        "frontend": full or bool(groups - {"pytest"}),
        "e2e": full or bool(groups - {"unit", "pytest"}),
        "container": full,
        "local": full,
        "standalone": full,
        "macos": macos,
        "full": full,
        "groups": "all" if full else ",".join(sorted(groups)) or "none",
    }


def changed_paths(base, head):
    if not all(re.fullmatch(r"[a-fA-F0-9]{40}", rev) for rev in (base, head)):
        return []
    try:
        # Keep both the source and destination of a rename, including unusual filenames.
        data = subprocess.check_output(
            ["git", "diff", "--name-only", "--no-renames", "-z", base, head, "--"]
        )
    except subprocess.CalledProcessError:
        return []
    return [os.fsdecode(p) for p in data.split(b"\0") if p]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="")
    parser.add_argument("--head", default="")
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--observe", action="store_true")
    args = parser.parse_args()
    plan = classify(changed_paths(args.base, args.head), args.full)
    outputs = "\n".join(f"{key}={str(value).lower()}" for key, value in plan.items())
    print(outputs)
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print(outputs, file=out)
    if "GITHUB_STEP_SUMMARY" in os.environ:
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
            title = (
                "Proposed CI scope (observation only)" if args.observe else "CI scope"
            )
            print(f"## {title}\n\n```\n{outputs}\n```", file=summary)


if __name__ == "__main__":
    main()
