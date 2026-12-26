"""Let ok-sp connect to Silver Palace and run its one-click daily."""

import re
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ...core import okscript
from ...core.overlay import ConfigOverlay
from ...core.process import kill_images, kill_python, run_quiet
from ...core.progress import Progress
from .settings import Settings

GAME = "SilverPalaceClient-Win64-Shipping.exe"
LAUNCHERS = ("SilverPalaceLauncherCN.exe", "SilverPalaceLauncherGlobal.exe")
# Match only the launcher locations recognized by ok-sp's src/game_start.py.
LAUNCHER_PATH = r"\\(?:SilverPalaceLauncherCN|SilverPalaceLauncherGlobal|PC Games\\754910\\TapTap)\\Launcher\.exe$"
RESULT = re.compile(r"DailyUnifiedTask:info_set 任务结果 一键日常 · (?P<status>[^·]+) · 动作 ")
COUNTS = "DailyUnifiedTask:info_set 结果统计 "
CONCLUSION = "DailyUnifiedTask:info_set 结论 "
ROAM_PARTIAL = "DailyUnifiedTask:info_set 结果 · 城中漫游/足迹 未完成（部分完成）"


@dataclass
class Outcome(okscript.Outcome):
    counts: str = ""
    conclusion: str = ""
    needs_review: bool = False
    short_on_footprints: bool = False
    pending: bool = False


def command(python: Path) -> list[str]:
    # DailyUnifiedTask rejects -e. Headless mode exits after wait_task().
    return [str(python), "main.py", "-t", "DailyUnifiedTask", "--headless"]


def read_line(line: str, outcome: Outcome) -> str | None:
    parsed = okscript.parse_line(line)
    if parsed is None:
        return None
    level, text = parsed
    if text.startswith(ROAM_PARTIAL):
        outcome.short_on_footprints = bool(re.search(r"还差 [1-9]\d* 足迹", text))
    elif text.startswith(COUNTS):
        outcome.counts = text.removeprefix(COUNTS)
    elif text.startswith(CONCLUSION):
        outcome.conclusion = text.removeprefix(CONCLUSION).split("｜建议", 1)[0]
    elif result := RESULT.match(text):
        outcome.finished = True
        counts = set(outcome.counts.split("；", 1)[0].split(" · "))
        outcome.pending = result["status"] == "结果待核验"
        if (result["status"] in ("部分完成", "结果待核验")
                and outcome.short_on_footprints and {"未开始 0", "未完成 1"} <= counts):
            outcome.needs_review = True
            outcome.conclusion = f"足迹不足，不重试。{outcome.conclusion}"
        elif outcome.pending:
            # A locked item counts as skipped on retry. Judge only the remaining work.
            outcome.needs_review = {"未开始 0", "未完成 0"} <= counts
            if not outcome.needs_review:
                reason = outcome.counts or "缺少结果统计"
                outcome.error = outcome.error or f"结果待核验：{reason}。{outcome.conclusion}"
        elif result["status"] != "完成":
            outcome.error = outcome.error or text.removeprefix("DailyUnifiedTask:info_set 任务结果 ")
    elif (okscript.TASK_STOPPED.search(text) or text.startswith("TaskExecutor:TaskDisabledException")
          or "do_start exception" in text or "waiting for game to start timed out" in text):
        outcome.error = outcome.error or text.split(" Traceback", 1)[0]
    return f"ok-sp {level} {text}"


def close_all(python: Path) -> None:
    kill_python(str(python))
    run_quiet(["powershell", "-NoProfile", "-Command",
               "Get-Process Launcher -ErrorAction SilentlyContinue | "
               f"Where-Object {{ $_.Path -match '{LAUNCHER_PATH}' }} | Stop-Process -Force"])
    kill_images((*LAUNCHERS, GAME))


def run_task(settings: Settings, log: Callable[[str], None], on_failure: Callable[[], None], *,
             overlay: ConfigOverlay | None = None) -> Outcome:
    outcome = Outcome()
    log("closing ok-sp, launcher and game before a fresh start")
    close_all(settings.oksp_python)  # A retry must not reconnect to a stuck game.
    with overlay or nullcontext():
        try:
            okscript.follow(command(settings.oksp_python), settings.oksp_path, settings.oksp_path / "logs",
                            settings.log_dir / "sp-daily.console.log", lambda line: read_line(line, outcome),
                            outcome, log, Progress(GAME),
                            on_failure=on_failure, name="ok-sp")
            return outcome
        finally:
            close_all(settings.oksp_python)
