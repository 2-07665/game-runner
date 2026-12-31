"""Command line for Silver Palace."""

import argparse
import sys

from ...core.runlog import RunLog
from ...core.settings import SettingsError
from ...core.sheet import SheetStore
from ...core.wake import wake_display
from . import TAG, oksp, settings, sheet
from .run import run


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="run.py sp")
    parser.add_argument("--settings", help="path to settings.toml")
    commands = parser.add_subparsers(dest="command", required=True)
    task = commands.add_parser("run", help="run one ok-sp task")
    task.add_argument("mode", choices=("daily",))
    task.add_argument("--force", action="store_true", help="run without consuming a pending skip")
    task.add_argument("--dry-run", action="store_true", help="show the command without starting or closing anything")
    commands.add_parser("check", help="verify paths and create the AUTO-MAS log")
    commands.add_parser("close", help="stop ok-sp, Silver Palace and its launcher")
    args = parser.parse_args(argv)
    try:
        config = settings.load(args.settings)
    except SettingsError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if args.command == "close":
        oksp.close_all(config.oksp_python)
        return 0
    path = config.log_dir / "sp-daily.log"
    if args.command == "check":
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.touch()
        files = (config.oksp_path / "main.py", config.oksp_python)
        for file in files:
            print(f"{'OK' if file.is_file() else 'FAIL'} {file}")
        try:
            store = SheetStore.open(config.sheet.id, config.sheet.service_account_file)
            switches = sheet.parse_config(store.rows(config.config_tab))
            print(f"OK {config.config_tab}: enabled={switches.enabled} skip_once={switches.skip_once}")
            changes, warning = switches.training_changes()
            if changes:
                print(f"DailyUnifiedTask: {changes['DailyUnifiedTask.json']}")
            if warning:
                print(f"WARN {warning}")
            rows = store.rows(config.runs_tab)
            if rows and rows[0] != sheet.RUNS_HEADER:
                print(f"FAIL {config.runs_tab}: expected {sheet.RUNS_HEADER}")
                return 1
            print(f"OK {config.runs_tab}: {max(0, len(rows) - 1)} runs")
        except Exception as exc:
            print(f"FAIL sheet: {exc}")
            return 1
        return int(not all(file.is_file() for file in files))
    log = RunLog(None if args.dry_run else path, TAG)
    if not args.dry_run:
        wake_display(log.line)
    try:
        return run(config, log, dry_run=args.dry_run, force=args.force)
    except BaseException as exc:
        if log.finished:
            raise
        code = log.finish(False, f"internal error: {type(exc).__name__}: {exc}")
        if isinstance(exc, Exception):
            return code
        raise
