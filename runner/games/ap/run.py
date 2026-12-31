"""``run <daily|extra|apap>``: one ok-ap task, or an APAP-NEXT workflow.

Steps: Sheet switches and options -> config overlay -> ok-ap (it starts the game) ->
verdict from ok-ap's log -> Sheet row -> final line.
"""

from __future__ import annotations

import datetime as dt
from typing import Callable

from ...core.overlay import ConfigOverlay
from ...core.process import save_screenshot
from ...core.runlog import RunLog
from ...core.sheet import SheetStore
from ... import ROOT
from . import apap, okap, plugins, sheet as sheet_mod
from .settings import Settings

TASK_NAMES = {"daily": "日常", "extra": "锄大地", "apap": "APAP工作流"}
STATUS_NAMES = {"success": "成功", "skipped": "跳过", "failure": "失败"}


def run(settings: Settings, mode: str, log: RunLog, *, dry_run: bool = False, force: bool = False,
        now: Callable[[], dt.datetime] = lambda: dt.datetime.now().astimezone()) -> int:
    started, say, notes = now(), log.line, []
    say(f"{'DRY RUN: ' if dry_run else ''}{mode}")
    backup_dir = settings.state_dir / "ap-overlay-backup"
    configs = settings.okap_path / "configs"
    if not dry_run:  # a run that was killed may have left ok-ap's configs changed
        for name in ConfigOverlay(configs, backup_dir, {}).restore():
            say(f"restored ok-ap config left over from an interrupted run: {name}")

    def finish(status: str, problem: str = "") -> int:
        minutes = round(max(0.0, (now() - started).total_seconds()) / 60, 1)
        row = [started.strftime("%Y-%m-%d %H:%M:%S"), TASK_NAMES[mode], STATUS_NAMES[status], minutes,
               "; ".join(filter(None, [*notes, problem]))]  # ``problem`` is also the place for a result summary
        if dry_run:
            say(f"would add to {settings.runs_tab}: {row}")
        else:
            try:
                (store or _open(settings)).add_row(settings.runs_tab, row, sheet_mod.RUNS_HEADER)
            except Exception as exc:
                say(f"could not write the Sheet row: {exc}")
        ok = status != "failure"
        summary = "; ".join(filter(None, [status, problem or "; ".join(notes)]))
        return log.finish(ok, summary + (" (dry run)" if dry_run else ""))

    # 1. The Sheet: switches and options. Without the Sheet the task runs with ok-ap's own settings.
    store, config = None, sheet_mod.SheetConfig()
    try:
        store = _open(settings)
        config = sheet_mod.parse_config(store.rows(settings.config_tab), mode)
    except Exception as exc:
        notes.append(f"读取表格配置失败，使用默认配置: {exc}")
        say(f"cannot read the Sheet, using defaults: {exc}")
    if (not config.enabled or config.skip_once) and not force:
        notes.append(f"{TASK_NAMES[mode]}任务设置为不执行")
        if config.skip_once and not dry_run and store is not None:
            try:
                store.set_value(settings.config_tab, sheet_mod.SWITCHES[mode][1], "FALSE")
            except Exception as exc:
                notes.append(f"清除跳过一次标记失败: {exc}")
        elif config.skip_once:
            say("would clear the skip-once flag in the Sheet")
        return finish("skipped")

    # 2. The task.
    if mode == "apap":
        return _apap(settings, say, finish, log, dry_run)
    task = okap.TASKS.get(mode) or settings.extra_task
    if not task:
        return finish("failure", "set extra_task in settings.toml [ap] (the class name of the ok-ap task)")
    if not (settings.okap_path / "main.py").is_file() or not settings.okap_python.is_file():
        return finish("failure", "ok-ap or its Python was not found; check okap_path in settings.toml")
    # ok-ap 0.12.1 migrates these files together. Restoring DailyTask alone would
    # roll back the old switches but leave their migrated values in the home files.
    home_files = ("HomeDailyTask.json", "HomeIncubateTask.json") if "DailyTask.json" in config.changes else ()
    changes = ConfigOverlay(configs, backup_dir, config.changes, backup_only=home_files)
    for name in plugins.sync(ROOT / "plugins", settings.okap_path, dry_run):
        say(f"{'would copy' if dry_run else 'copied'} our plugin {name} into ok-ap's ok_import")
    if dry_run:
        for line in changes.preview() or ["no config changes"]:
            say(f"overlay: {line}")
        say(f"ok-ap command (in {settings.okap_path}): " + " ".join(okap.command(settings.okap_python, task)))
        return log.finish(True, "dry run, nothing was started or written")
    shot = settings.root / "screenshots" / f"ap-{mode}-{started.strftime('%Y%m%d-%H%M%S')}.png"
    with changes:
        outcome = okap.run_task(
            settings.okap_path, settings.okap_python, task, say,
            settings.log_dir / f"ap-{mode}.console.log",
            on_failure=lambda: say(f"screenshot saved: {shot}") if save_screenshot(shot) else None,
        )
    say(f"ok-ap ended: exit code {outcome.exit_code}, finished={outcome.finished}, error={outcome.error or 'none'}")

    # 3. The verdict, from what ok-ap itself logged.
    status, problem = judge(outcome)
    if outcome.kills is not None:
        notes.append(f"击败首领 {outcome.kills} 次")
    notes.extend(outcome.notes)
    return finish(status, problem)


def _apap(settings: Settings, say, finish, log: RunLog, dry_run: bool) -> int:
    """ok-ap logs in, APAP-NEXT runs the saved workflow and sends its own report."""
    if settings.apap_path is None or not (settings.apap_path / apap.EXE).is_file():
        return finish("failure", f"{apap.EXE} was not found; set apap_path in settings.toml [ap]")
    if not settings.apap_workflow:
        return finish("failure", "set apap_workflow in settings.toml [ap] (the name of a workflow saved in APAP-NEXT)")
    result = settings.state_dir / "apap-result.json"
    if dry_run:
        say(f"would log in with ok-ap ({okap.LOGIN_TASK}), then run: "
            + " ".join(apap.command(settings.apap_path, settings.apap_workflow, result)))
        return log.finish(True, "dry run, nothing was started or written")
    close_all(settings)
    try:
        problem = okap.login(settings.okap_path, settings.okap_python, say)
        ok, summary = (False, f"登录失败: {problem}") if problem else apap.run_workflow(
            settings.apap_path, settings.apap_workflow, result, say)
        if not ok:
            shot = settings.root / "screenshots" / f"ap-apap-{dt.datetime.now():%Y%m%d-%H%M%S}.png"
            if save_screenshot(shot):
                say(f"screenshot saved: {shot}")
    finally:
        close_all(settings)
    return finish("success" if ok else "failure", summary)


def close_all(settings: Settings) -> None:
    """Nothing may stay open: APAP-NEXT, ok-ap, the game."""
    apap.close()
    okap.close_all(settings.okap_python)


def judge(outcome: okap.Outcome) -> tuple[str, str]:
    if outcome.error:
        return "failure", outcome.error
    if not outcome.finished:
        return "failure", "ok-ap 未报告任务完成"
    if outcome.incomplete:  # ok-ap itself calls this run a success; a retry usually completes it
        return "failure", f"未完成或失败: {outcome.incomplete}"
    return "success", ""


def _open(settings: Settings) -> SheetStore:
    return SheetStore.open(settings.sheet.id, settings.sheet.service_account_file)
