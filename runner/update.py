"""Move the game-script checkouts to their newest stable release.

Run by AUTO-MAS as the first entry of the daily queue:
    python run.py update            update every script named in settings.toml
    python run.py update --dry-run  only say what would happen
    python run.py update --resync   also sync packages when the version is already current

A stable release is a git tag like v3.8.28 (no -beta or other suffix).
``[update]`` in settings.toml can hold a script on one version or freeze it:
    ok-ww = ""          follow the newest stable release (normal)
    ok-ww = "v3.8.27"   stay on exactly this release, e.g. when a newer one is broken
    ok-ww = "hold"      do not touch the checkout at all
The last log line is UPDATE_SUCCESS or UPDATE_FAILURE, written once.
Only the checkout and its dedicated virtual environment are updated.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys

from .core import settings as settings_mod
from .core.runlog import RunLog

TAG = "UPDATE"
# name in [update] -> (game table in settings.toml, key of the checkout folder)
PROJECTS = {"ok-ww": ("ww", "okww_path"), "ok-ap": ("ap", "okap_path"), "ok-sp": ("sp", "oksp_path")}

log = print  # replaced by the run's log in main()

STABLE_TAG = re.compile(r"^v\d+(\.\d+)+$")
HOLD = "hold"


class UpdateError(Exception):
    pass


def find_tool(name):
    found = shutil.which(name)
    if found:
        return found
    home = os.path.expanduser("~")
    for folder in (os.path.join(home, ".local", "bin"), os.path.join(home, ".cargo", "bin"),
                   r"C:\Program Files\Git\cmd"):
        candidate = os.path.join(folder, name + ".exe")
        if os.path.isfile(candidate):
            return candidate
    raise UpdateError("{} was not found on this machine".format(name))


def run(command, cwd, timeout):
    """Run a command; return its output, or raise UpdateError with the tail of it."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    env.pop("VIRTUAL_ENV", None)  # uv must use the project's own .venv, not ours
    try:
        done = subprocess.run(command, cwd=cwd, env=env, timeout=timeout, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        raise UpdateError("{} did not finish in {} s".format(" ".join(command[1:3]), timeout))
    if done.returncode != 0:
        tail = " | ".join(done.stdout.strip().splitlines()[-6:])
        raise UpdateError("{} failed ({}): {}".format(" ".join(command[1:3]), done.returncode, tail))
    return done.stdout.strip()


def version_key(tag):
    return tuple(int(part) for part in tag[1:].split("."))


def newest_stable(tags):
    stable = [tag for tag in tags if STABLE_TAG.match(tag)]
    return max(stable, key=version_key) if stable else None


def sync_dependencies(name, uv, path, git):
    # An exact sync: packages the project does not ask for are removed from its .venv.
    # Nothing else may live there (game-runner has its own .venv).
    python = os.path.join(path, ".venv", "Scripts", "python.exe")
    if name == "ok-sp":
        # ok-sp pins Windows wheels and their hashes in requirements.txt.
        if not os.path.isfile(python):
            run([uv, "venv", "--python", "3.12", ".venv"], path, 300)
        command = [uv, "pip", "sync", "--python", python, "--only-binary", ":all:",
                   "--require-hashes", "requirements.txt"]
    else:
        command = [uv, "sync"]
        if run([git, "ls-files", "uv.lock"], path, 60):
            command.append("--frozen")
    run(command, path, 1800)
    # uv can report success while a package is broken (seen 2026-12-12: cv2 gone after two
    # packages that share its files were swapped). Prove the scripts' basics still import.
    run([python, "-c", "import cv2, ok"], path, 300)


def update_project(name, path, pin, git, uv, dry_run, resync=False):
    """Return a one-line result; raise UpdateError when the project needs attention."""
    if pin == HOLD:
        return "held by [update] in settings.toml, not touched"
    if not os.path.isdir(os.path.join(path, ".git")):
        raise UpdateError("{} is not a git checkout".format(path))

    listing = run([git, "ls-remote", "--tags", "--refs", "origin"], path, 300)
    tags = [line.split("refs/tags/", 1)[1] for line in listing.splitlines() if "refs/tags/" in line]
    target = pin or newest_stable(tags)
    if not target:
        raise UpdateError("no stable release tag found")
    if target not in tags:
        raise UpdateError("pinned version {} does not exist upstream".format(target))

    shallow = run([git, "rev-parse", "--is-shallow-repository"], path, 60) == "true"
    fetch = [git, "fetch", "--no-tags", "--force", "origin", "refs/tags/{0}:refs/tags/{0}".format(target)]
    if shallow:
        fetch.insert(2, "--depth=1")
    if not dry_run:
        run(fetch, path, 900)
        target_commit = run([git, "rev-parse", "{}^{{commit}}".format(target)], path, 60)
    else:
        target_commit = None

    previous_commit = run([git, "rev-parse", "HEAD"], path, 60)
    previous_branch = run([git, "branch", "--show-current"], path, 60)
    previous = previous_branch or previous_commit
    described = previous_branch or run([git, "describe", "--tags", "--always"], path, 60)

    if dry_run:
        return "on {} ({}), would move to {}{}".format(
            described, previous_commit[:8], target, " (pinned)" if pin else "")
    if target_commit == previous_commit and not previous_branch:
        if resync:
            sync_dependencies(name, uv, path, git)
            return "already on {}, packages synced again".format(target)
        return "already on {}{}".format(target, " (pinned)" if pin else "")

    dirty = run([git, "status", "--porcelain", "--untracked-files=no"], path, 120)
    if dirty:
        raise UpdateError("tracked files were changed locally, not updating: {}".format(
            ", ".join(line[3:] for line in dirty.splitlines()[:5])))

    log("{}: {} ({}) -> {}".format(name, described, previous_commit[:8], target))
    try:
        run([git, "checkout", "--detach", target], path, 300)
        sync_dependencies(name, uv, path, git)
    except UpdateError as error:
        log("{}: update failed, going back to {}: {}".format(name, described, error))
        try:
            run([git, "checkout", "--force", previous], path, 300)
            sync_dependencies(name, uv, path, git)
        except UpdateError as second:
            raise UpdateError("update failed AND going back failed, fix by hand: {}".format(second))
        raise UpdateError("update to {} failed, still on {}: {}".format(target, described, error))
    return "updated {} -> {}{}".format(described, target, " (pinned)" if pin else "")


def main(argv=None):
    global log
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="run.py update", description=__doc__.splitlines()[0])
    parser.add_argument("--settings", help="path to settings.toml (default: next to this project)")
    parser.add_argument("--dry-run", action="store_true", help="only say what would happen")
    parser.add_argument("--resync", action="store_true", help="sync packages even when the version is current")
    args = parser.parse_args(argv)
    try:
        data, path = settings_mod.load_toml(args.settings)
    except settings_mod.SettingsError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    runlog = RunLog(path.parent / "logs" / "update.log", TAG)
    log = runlog.line

    log("update check started{}".format(" (dry run)" if args.dry_run else ""))
    try:
        git, uv = find_tool("git"), find_tool("uv")
    except Exception as error:
        return runlog.finish(False, str(error))
    pins = {key: str(value).strip() for key, value in (data.get("update") or {}).items()}
    unknown = sorted(set(pins) - set(PROJECTS))
    if unknown:
        log("[update] in settings.toml names unknown scripts: {}".format(", ".join(unknown)))

    results, failures = [], []
    for name, (game, key) in PROJECTS.items():
        folder = str((data.get(game) or {}).get(key) or "").strip()
        if not folder:
            continue  # this game is not set up on this machine
        try:
            result = update_project(name, str(settings_mod.resolve(path.parent, folder)), pins.get(name, ""),
                                    git, uv, args.dry_run, args.resync)
            log("{}: {}".format(name, result))
            results.append("{} {}".format(name, result))
        except Exception as error:
            log("{}: problem: {}".format(name, error))
            failures.append("{}: {}".format(name, error))
    if failures:
        return runlog.finish(False, "; ".join(failures))
    return runlog.finish(True, "; ".join(results) or "no scripts are set up")
