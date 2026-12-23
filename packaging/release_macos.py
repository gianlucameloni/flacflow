"""Recover the Mac release after a hosted runner shortage."""

import argparse
import fcntl
import os
import platform
import shutil
import subprocess
import sys
import time
from contextlib import chdir
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from release_assets import DMG, ZIP, Release, api, files, tag

REPO = "gianlucameloni/flacflow"
QUEUE_SECONDS = 300
POLL_SECONDS = 15


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def preflight():
    if platform.machine() != "arm64" or platform.system() != "Darwin" or int(platform.mac_ver()[0].split(".")[0]) < 15:
        raise RuntimeError("Use an Apple Silicon Mac with macOS 15 or newer")
    for tool in ("git", "gh", "uv", "npm", "node", "swiftc", "clang", "make",
                 "hdiutil", "codesign", "ruby", "sips", "iconutil"):
        if not shutil.which(tool):
            raise RuntimeError(f"Missing tool: {tool}")
    run("xcrun", "--find", "swiftc")
    run("gh", "auth", "status", stdout=subprocess.DEVNULL)


def desktop_runs(release):
    title = f"Desktop macos {release.tag} @ {release.sha}"
    url = "actions/workflows/desktop.yml/runs?event=workflow_dispatch&branch=main&per_page=100"
    return [r for r in api(REPO, url)["workflow_runs"] if r["display_title"] == title]


def ensure_inactive(release):
    if any(r["status"] != "completed" for r in desktop_runs(release)):
        raise RuntimeError("A GitHub Mac build is active. Stop local publication.")


def job_for(run_id):
    jobs = api(REPO, f"actions/runs/{run_id}/jobs")["jobs"]
    if len(jobs) > 1:
        raise RuntimeError("Expected an isolated Mac workflow")
    return jobs[0] if jobs else None


def queued(job):
    if not job or job["status"] != "queued" or job.get("runner_id") or job.get("runner_name"):
        return False
    since = datetime.fromisoformat(job["created_at"])
    return (datetime.now(timezone.utc) - since).total_seconds() >= QUEUE_SECONDS


def infrastructure_failure(job):
    # Capacity warnings can also appear on jobs that subsequently started and failed.
    if not job or job.get("runner_id") or job.get("runner_name"):
        return False
    annotations = api(REPO, f"check-runs/{job['id']}/annotations")
    return any("job was not acquired by runner" in a["message"].lower() for a in annotations)


def wait_for_github(release):
    while True:
        matches = desktop_runs(release)
        if not matches:
            raise RuntimeError("No matching Mac run. Dispatch desktop.yml on main first.")
        active = [r for r in matches if r["status"] != "completed"]
        if len(active) > 1:
            raise RuntimeError("Multiple Mac builds are active. Check GitHub Actions.")
        current = active[0] if active else matches[0]
        run_id = current["id"]
        print(current["html_url"], current["status"], flush=True)
        if current["conclusion"] == "success":
            assets = release.assets()
            if not all(assets.get(path.name) for path in files("macos")):
                raise RuntimeError("GitHub reported success with missing Mac files")
            return False
        job = job_for(run_id)
        if not active:
            if infrastructure_failure(job):
                return True
            raise RuntimeError("Check the failed GitHub job before publishing")
        if current["status"] in ("queued", "in_progress") and queued(job):
            latest = api(REPO, f"actions/runs/{run_id}")
            if (latest["status"] in ("queued", "in_progress")
                    and latest["run_attempt"] == current["run_attempt"] and queued(job_for(run_id))):
                run("gh", "run", "cancel", str(run_id), "--repo", REPO)
                for _ in range(24):
                    result = api(REPO, f"actions/runs/{run_id}")
                    if result["status"] == "completed":
                        if result["conclusion"] != "cancelled":
                            break
                        ensure_inactive(release)
                        return True
                    time.sleep(5)
                else:
                    raise RuntimeError("Cancellation unconfirmed. Stop local publication.")
        time.sleep(POLL_SECONDS)


def build(version):
    if not ZIP.exists():
        run("npm", "ci", "--prefix", "frontend")
        run("npm", "run", "build", "--prefix", "frontend")
        run(sys.executable, "packaging/bundle.py", version)
        run("bash", "packaging/standalone/build-audio.sh", "audio")
        run(sys.executable, "packaging/standalone/build.py")
    run(sys.executable, "packaging/smoke.py", ZIP)
    if not DMG.exists():
        run("bash", "packaging/macos/build.sh", version)
    run("bash", "packaging/macos/check.sh", version)
    with open("flacflow-desktop.rb", "wb") as cask:
        run(sys.executable, "packaging/macos/cask.py", version, stdout=cask)
    run("ruby", "-c", "flacflow-desktop.rb")


def recover(release, dry_run):
    with TemporaryDirectory(suffix="-flacflow-" + datetime.now().date().isoformat()) as tmp:
        run("git", "clone", "--quiet", "--no-checkout", "--single-branch", "--branch", "main",
            f"https://github.com/{REPO}.git", tmp)
        with chdir(tmp):
            run("git", "fetch", "--quiet", "origin", "tag", release.tag)
            release.checkout()
            release.prepare()
            build(release.version)
            if not dry_run:
                ensure_inactive(release)
            release.publish(dry_run=dry_run)
            print(Path("flacflow-desktop.rb").read_text())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["check", "dry-run", "publish"])
    mode = parser.parse_args().mode
    version = os.getenv("VERSION", "")
    ref = tag(version)
    preflight()
    sha = api(REPO, "commits/" + ref)["sha"]
    release = Release(REPO, version, sha, "macos")
    assets = release.assets()
    print(f"{ref} @ {sha}", flush=True)
    for path in files("macos"):
        print(path.name, assets.get(path.name, "missing"), flush=True)
    if ZIP.name not in assets and not shutil.which("pkg-config"):
        raise RuntimeError("Install pkg-config before recovering a missing Mac ZIP (brew install pkgconf)")
    if mode == "check":
        return
    gitdir = subprocess.check_output(["git", "rev-parse", "--git-common-dir"], text=True).strip()
    with open(Path(gitdir) / "release-macos.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if mode == "dry-run" or wait_for_github(release):
            recover(release, mode == "dry-run")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
