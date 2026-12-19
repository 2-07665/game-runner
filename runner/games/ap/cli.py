"""Command line: ``python run.py ap <command>``."""

from __future__ import annotations

import argparse
import sys

from ...core.runlog import RunLog
from ...core.settings import SettingsError
from ...core.sheet import SheetStore, parse_cells
from ...core.process import run_quiet
from . import TAG, okap, run as run_mod, settings as settings_mod, sheet as sheet_mod

MODES = ("daily", "extra", "kibo")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="run.py ap", description="Run ok-ap tasks for AUTO-MAS.")
    parser.add_argument("--settings", help="path to settings.toml (default: next to this project)")
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("run", help="run one task (what AUTO-MAS calls)")
    p.add_argument("mode", choices=MODES)
    p.add_argument("--dry-run", action="store_true", help="decide and print; start and write nothing")
    p.add_argument("--force", action="store_true", help="run even if the Sheet says skip")
    p.add_argument("--report-only", action="store_true",
                   help="kibo only: no game, send the report of the patrols AutoPilot has saved, as a test")
    p.set_defaults(handler=cmd_run)
    p = commands.add_parser("close", help="close the game, ok-ap and AutoPilot (for an AUTO-MAS after-task hook)")
    p.set_defaults(handler=cmd_close)
    p = commands.add_parser("check", help="verify the setup; creates the empty log files AUTO-MAS asks for")
    p.set_defaults(handler=cmd_check)
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except SettingsError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


def cmd_run(args: argparse.Namespace) -> int:
    settings = settings_mod.load(args.settings)
    log = RunLog(None if args.dry_run else settings.log_dir / f"ap-{args.mode}.log", TAG)
    try:
        return run_mod.run(settings, args.mode, log, dry_run=args.dry_run, force=args.force,
                           report_only=args.report_only and args.mode == "kibo")
    except BaseException as exc:  # the final line must be written whatever happens
        if log.finished:
            raise
        code = log.finish(False, f"internal error: {type(exc).__name__}: {exc}")
        if isinstance(exc, Exception):
            return code
        raise


def cmd_close(args: argparse.Namespace) -> int:
    settings = settings_mod.load(args.settings)
    run_quiet(["taskkill", "/F", "/IM", "APAP-实机.exe"])
    okap.close_all(settings.okap_python)
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    settings = settings_mod.load(args.settings)
    failed = False

    def report(ok: bool, item: str, detail: str) -> None:
        nonlocal failed
        failed = failed or not ok
        print(f"{'OK  ' if ok else 'FAIL'} {item}: {detail}")

    report((settings.okap_path / "main.py").is_file(), "ok-ap", str(settings.okap_path))
    report(settings.okap_python.is_file(), "ok-ap python", str(settings.okap_python))
    if settings.apap_path is not None:
        report((settings.apap_path / "APAP-实机.exe").is_file(), "AutoPilot", str(settings.apap_path))
        print(f"{'OK  ' if settings.kibo.get('discord_webhook') else 'NOTE'} kibo discord_webhook: "
              + ("set" if settings.kibo.get("discord_webhook") else "not set; finds are only logged"))
    for file in sorted({file for _, (file, _, _) in sheet_mod.DAILY_OPTIONS.items()}):
        found = (settings.okap_path / "configs" / file).is_file()
        report(found, f"ok-ap configs/{file}", "found" if found else "missing; open ok-ap once so it writes its config files")
    for file in sorted({file for _, (file, _, _) in sheet_mod.EXTRA_OPTIONS.items()}):
        if not (settings.okap_path / "configs" / file).is_file():  # a plugin's file appears after its first run
            print(f"NOTE ok-ap configs/{file}: not there yet; ok-ap writes it when the task first runs")
    try:
        store = SheetStore.open(settings.sheet.id, settings.sheet.service_account_file)
        rows = store.rows(settings.config_tab)
        for mode in MODES:
            config = sheet_mod.parse_config(rows, mode)
            report(True, f"sheet {settings.config_tab} [{mode}]",
                   f"enabled={config.enabled} skip_once={config.skip_once} sets={sum(map(len, config.changes.values()))} options")
        unknown = sorted(set(parse_cells(rows)) - sheet_mod.known_labels())
        if unknown:
            print(f"NOTE sheet {settings.config_tab}: labels not used by game-runner: {', '.join(unknown)}")
        store.rows(settings.runs_tab)
        report(True, f"sheet {settings.runs_tab}", "opened")
    except Exception as exc:
        report(False, "sheet", f"{exc}. Create the tabs {settings.config_tab} and {settings.runs_tab} yourself")
    for name in (f"ap-{mode}.log" for mode in MODES):  # AUTO-MAS only accepts a log path that exists
        path = settings.log_dir / name
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
            print(f"created logs/{name}")
    print("Not ready: fix the FAIL lines." if failed else "All good.")
    return 1 if failed else 0
