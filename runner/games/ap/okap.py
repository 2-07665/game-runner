"""Start one ok-ap task, read its log, and report what happened.

ok-ap starts the game itself. With ``-e`` it closes the game and itself after a success;
after a failure both stay open, so we close them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ...core import okscript
from ...core.process import kill_images, kill_python
from ...core.progress import Progress

GAME_PROCESSES = ("AzurPromilia.exe", "AzurPromiliaJP.exe")
TASKS = {"daily": "DailyTask"}  # mode -> ok-ap task class; "extra" comes from settings
TIMEOUTS = {"daily": 25 * 60}  # seconds, whole attempt; extra has extra_minutes in settings, kibo its own limits

# Log lines we react to. They are listed in docs/maintaining.md.
START_FAILED = ("waiting for game to start timed out", "do_start exception")
INCOMPLETE = re.compile(r"以下任务未完成或失败: ?(?P<which>.*)$")  # DailyTask: sub-tasks that returned False
FAIL_MARK = re.compile(r"任务失败标记 \| (?P<reason>.*)$")
UNFINISHED = re.compile(r"(?P<note>以下首领未能完成.*)$")  # our world boss plugin: a note, not a failure
KILLS = re.compile(r"info_set 已击败首领 (?P<count>\d+)")  # our world boss plugin: running total, the last one counts


@dataclass
class Outcome(okscript.Outcome):
    incomplete: str = ""  # sub-tasks the daily reported as not done
    notes: list[str] = field(default_factory=list)
    kills: int | None = None  # world boss plugin: bosses defeated in this run


def command(python: Path, task: str) -> list[str]:
    """ok-ap's own command line. The task is named by class, because list positions change between versions."""
    return [str(python), "main.py", "-t", task, "-e"]


def read_line(line: str, outcome: Outcome) -> str | None:
    """Update ``outcome`` from one ok-ap log line. Returns the text to relay, if any."""
    parsed = okscript.parse_line(line)
    if parsed is None:
        return None
    level, text = parsed
    if stopped := okscript.TASK_STOPPED.search(text):
        outcome.error = outcome.error or f"ok-ap task stopped with an exception: {stopped['name'].strip()}"
        text = text.split(" Traceback", 1)[0]
    elif any(marker in text for marker in START_FAILED):
        outcome.error = outcome.error or "ok-ap could not start the game in time"
    elif okscript.TASK_FINISHED in text:
        outcome.finished = True
    elif incomplete := INCOMPLETE.search(text):
        outcome.incomplete = incomplete["which"].strip()
    elif mark := FAIL_MARK.search(text):
        if mark["reason"] not in outcome.notes:
            outcome.notes.append(mark["reason"].strip())
    elif kills := KILLS.search(text):
        outcome.kills = int(kills["count"])
    elif unfinished := UNFINISHED.search(text):
        if unfinished["note"] not in outcome.notes:
            outcome.notes.append(unfinished["note"].strip())
    return f"ok-ap {level} {text}"


def close_all(python: Path) -> None:
    """Close the game and any ok-ap still running, e.g. after a failure or a cut-off attempt."""
    kill_python(str(python))
    kill_images(GAME_PROCESSES)


def run_task(okap_path: Path, python: Path, task: str, timeout: float, log: Callable[[str], None],
             console_log: Path, on_failure: Callable[[], None] | None = None) -> Outcome:
    """One attempt: clean start, one ok-ap task, clean-up. Never raises for task failures."""
    outcome = Outcome()
    close_all(python)  # a game left half-way by an earlier attempt makes the next one fail
    log(f"starting ok-ap task {task}")
    okscript.follow(command(python, task), okap_path, okap_path / "logs", console_log,
                    lambda line: read_line(line, outcome), outcome, timeout, log, Progress(GAME_PROCESSES[0]),
                    on_failure=on_failure, name="ok-ap")
    close_all(python)
    return outcome
