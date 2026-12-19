"""Run one task of an ok-script project (ok-ww, ok-ap, ...) and follow its log.

The project is used only through its own command line and its log files. Nothing is
imported from it, and nothing inside it is changed.
"""

from __future__ import annotations

import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .process import LogFollower, run_quiet
from .progress import Progress

# "2026-12-18 06:24:16,983 INFO TaskExecutor DailyTask:日常完成!"
LOG_LINE = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d+ (?P<level>\w+) \S+ (?P<text>.*)$")
TASK_STOPPED = re.compile(r"TaskExecutor:(?P<name>.*?) exception stopped")
TASK_FINISHED = "Successfully Executed Task"  # with -e, logged just before the script closes the game and itself
ERROR_GRACE_SECONDS = 15  # after a task error, let the script save its screenshot, then stop it


@dataclass
class Outcome:
    finished: bool = False  # the script said the task ran to the end
    error: str = ""  # fatal: the attempt failed
    warnings: list[str] = field(default_factory=list)  # problems the task carried on from
    exit_code: int | None = None


def parse_line(line: str) -> tuple[str, str] | None:
    """(level, text) of one log line; None for DEBUG lines and for text that is not a log line."""
    match = LOG_LINE.match(line.rstrip())
    if not match or match["level"] == "DEBUG":
        return None
    return match["level"], match["text"]


def follow(command: list[str], cwd: Path, logs_dir: Path, console_log: Path, read_line: Callable[[str], str | None],
           outcome: Outcome, timeout: float, log: Callable[[str], None], progress: Progress, *,
           env: dict[str, str] | None = None, on_failure: Callable[[], None] | None = None,
           name: str = "the script") -> Outcome:
    """Start the script, relay its log, stop it on an error or at the time limit. Never raises for task failures.

    ``read_line`` updates ``outcome`` from one log line and returns the text to relay, if any.
    ``on_failure`` runs while the game is still on screen, before anything is closed.
    """
    follower = LogFollower(logs_dir)
    console_log.parent.mkdir(parents=True, exist_ok=True)
    with console_log.open("w", encoding="utf-8", errors="replace") as console:
        process = subprocess.Popen(command, cwd=str(cwd), stdout=console, env=env,
                                   stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        deadline = time.monotonic() + timeout
        stop_at: float | None = None
        last_relayed = ""
        try:
            while True:
                for line in follower.new_lines():
                    relay = read_line(line)
                    if relay and relay != last_relayed:
                        log(relay)
                        last_relayed = relay
                now = time.monotonic()
                if process.poll() is not None:
                    break
                if outcome.error and stop_at is None:
                    stop_at = now + ERROR_GRACE_SECONDS
                if stop_at is not None and now >= stop_at:
                    break
                if now >= deadline:
                    outcome.error = f"timed out after {timeout / 60:g} minutes"
                    break
                if note := progress.poll(now):
                    log(note)
                time.sleep(1)
        finally:
            if outcome.error and on_failure is not None:
                on_failure()
            if process.poll() is None:
                run_quiet(["taskkill", "/F", "/T", "/PID", str(process.pid)])
                try:
                    process.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    pass
            outcome.exit_code = process.poll()
    for line in follower.new_lines():  # lines written while the script was closing
        read_line(line)
    if not outcome.error and not outcome.finished and outcome.exit_code:
        outcome.error = f"{name} exited with code {outcome.exit_code} before the task finished; see {console_log.name}"
    return outcome
