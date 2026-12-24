"""Start the game and ok-ww, follow ok-ww's log, and report what happened.

ok-ww is used only through ok-script's command (``python -m ok run_task <Task> -e``)
and its log file. Nothing is imported from it.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ...core import okscript
from ...core.process import LogFollower, kill_images, kill_python, save_screenshot  # noqa: F401
from ...core.progress import Progress
from . import gamewin
from .settings import Account

GAME_PROCESSES = ("Wuthering Waves.exe", "Client-Win64-Shipping.exe")
TIMEOUTS = {"daily": 40 * 60, "stamina": 20 * 60, "weekly": 40 * 60}  # seconds, whole attempt

# Log lines we react to. They are listed in docs/maintaining.md.
TASK_STOPPED = okscript.TASK_STOPPED
TASK_ERROR_INFO = re.compile(r":info_set (?:Error|错误|錯誤)\s+(?P<reason>\S.*)$")
STAMINA_SEEN = re.compile(r":info_set (?P<kind>current_stamina|back_up_stamina) (?P<value>\d+)\s*$")
# After its last spend ok-ww logs what is left, as plain text: "current stamina: 19 not enough to continue".
STAMINA_LEFT = re.compile(r":current stamina: (?P<value>\d+) (?:not enough to continue|must_use completed)")
TASK_FINISHED = okscript.TASK_FINISHED
START_FAILED = "ok:start error"  # ok-ww gave up waiting for the game window, then exits with code 0
GAME_CLIENT = GAME_PROCESSES[1]
GAME_START_SECONDS = 300  # for the game window to appear after one launch, 重试 clicks included
GAME_LAUNCHES = 3  # a fresh launch gets past a 网络异常 box that 重试 does not clear
GARDEN_DONE = ("Garden task completed; limit reached", "乐园任务完成", "已达到上限")
BENIGN_ERRORS = ("can not battle pass, maybe ended",)


@dataclass
class Outcome(okscript.Outcome):
    garden_done: bool = False
    # [stamina, backup] as the game showed them before each spend, then what ok-ww said was left at the end.
    stamina_seen: list[list[int]] = field(default_factory=list)


def _launcher_data(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _lowest_installed_tier(folder: Path, tiers: dict) -> str:
    # Saved tiers can outlive an uninstall, so prefer the installation manifest.
    bundles = _launcher_data(folder / "launcherDownloadConfig.json").get("bundles")
    for source in (bundles, tiers):
        if isinstance(source, dict):
            available = {key.lower() for key in source}
            for tier in ("sd", "hd", "uhd"):
                if tier in available:
                    return tier
    return "hd"


def game_command(account: Account) -> list[str]:
    folder = account.game_exe.parent
    state = _launcher_data(folder / "Client" / "Saved" / "LauncherBridge" / "PackageState.json")
    tiers = state.get("tiers")
    tiers = {k.lower(): v for k, v in tiers.items()} if isinstance(tiers, dict) else {}
    tier = _lowest_installed_tier(folder, tiers)
    command = [str(account.game_exe), "Client", f"-krqlv={tier}"]
    entry = tiers.get(tier)
    package = entry.get("packageType") if isinstance(entry, dict) else None
    if package in ("min", "max"):
        command.append(f"-krpkg={package}")
    return [*command, "-SkipSplash"]


def client_exe(account: Account) -> Path:
    """The game client inside an install. ok-ww starts the game whose client path is in its devices.json."""
    return account.game_exe.parent / "Client" / "Binaries" / "Win64" / GAME_CLIENT


def device_changes(account: Account) -> dict[str, dict]:
    """Overlay entry that points ok-ww at this account's game install."""
    return {"devices.json": {"pc_full_path": str(client_exe(account))}}


HOOK_DIR = Path(__file__).resolve().parent / "okww_hook"
CONFIG_TARGET = "wwrunner_okww_config:config"  # ok-ww's config without WGC_HDR; see okww_hook


def okww_python(okww_path: Path, configured: Path | None = None) -> str:
    """The Python that runs ok-ww: ``okww_python`` from settings, else ok-ww's own .venv, else ours."""
    if configured is not None:
        return str(configured)
    own = okww_path / ".venv" / "Scripts" / "python.exe"
    return str(own) if own.is_file() else sys.executable


def okww_command(task: str, python: str = sys.executable) -> list[str]:
    """ok-script's own command for one task without the UI; ``-e`` closes game and app after success."""
    return [python, "-m", "ok", "run_task", task, "-e", "-c", CONFIG_TARGET]


def okww_environment() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(HOOK_DIR), env.get("PYTHONPATH", "")]))
    return env


def read_line(line: str, outcome: Outcome) -> str | None:
    """Update ``outcome`` from one ok-ww log line. Returns the text to relay, if any."""
    parsed = okscript.parse_line(line)
    if parsed is None:
        return None
    level, text = parsed
    if START_FAILED in text:
        outcome.error = outcome.error or "ok-ww could not start the task (game window not ready in time)"
    elif stopped := TASK_STOPPED.search(text):
        outcome.error = outcome.error or f"ok-ww task stopped with an exception: {stopped['name'].strip()}"
    elif info := TASK_ERROR_INFO.search(text):
        reason = info["reason"].strip()
        if not any(benign in reason for benign in BENIGN_ERRORS) and reason not in outcome.warnings:
            outcome.warnings.append(reason)
    elif TASK_FINISHED in text:
        outcome.finished = True
    if seen := STAMINA_SEEN.search(text):
        if seen["kind"] == "current_stamina":
            outcome.stamina_seen.append([int(seen["value"]), 0])
        elif outcome.stamina_seen:
            outcome.stamina_seen[-1][1] = int(seen["value"])
    elif left := STAMINA_LEFT.search(text):
        backup = outcome.stamina_seen[-1][1] if outcome.stamina_seen else 0
        outcome.stamina_seen.append([int(left["value"]), backup])
    if "GardenTask" in text and any(marker in text for marker in GARDEN_DONE):
        outcome.garden_done = True
    return f"ok-ww {level} {text}"


def kill_game() -> None:
    kill_images(GAME_PROCESSES)


def kill_stray_okww(python: str) -> None:
    """Stop an ok-ww left running by an attempt that AUTO-MAS cut off at a time limit."""
    kill_python(python)


def start_game(account: Account, log: Callable[[str], None], progress: Progress,
               new_watcher: Callable[[], gamewin.StartWatcher] | None = None,
               launch: Callable[[], object] | None = None, kill: Callable[[], None] | None = None,
               clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep) -> str:
    """Start the game and wait for its real window. Returns "" or the reason it failed.

    When the 网络异常 box stays after every click on 重试, the game is closed and started
    again, up to ``GAME_LAUNCHES`` launches in all.
    """
    new_watcher = new_watcher or (lambda: gamewin.StartWatcher(account.game_exe.parent))
    reason = ""
    for number in range(1, GAME_LAUNCHES + 1):
        watcher = new_watcher()
        command = game_command(account)
        log(f"starting game: {subprocess.list2cmdline(command)}" + (f" (launch {number} of {GAME_LAUNCHES})" if number > 1 else ""))
        try:
            (launch or (lambda: subprocess.Popen(command, cwd=str(account.game_exe.parent))))()
        except OSError as exc:
            return f"could not start the game: {exc}"
        reason = f"no game window after {GAME_START_SECONDS // 60} minutes"
        box_stayed = False
        deadline = clock() + GAME_START_SECONDS
        while clock() < deadline:
            sleep(2)
            state, note = watcher.poll(clock())
            if note:
                log(note)
            if state == "ready":
                log(f"game window is ready ({watcher.game.describe()}); bringing it to the front")
                if launch is None:
                    gamewin.bring_to_front(watcher.game)  # ok-ww cannot capture a game that is behind other windows
                return ""
            if state == "failed":
                reason, box_stayed = note or "game start failed", True
                break
            if note := progress.poll(clock()):
                log(note)
        if not box_stayed or number == GAME_LAUNCHES:
            break
        log("closing the game and starting it again")
        for line in gamewin.describe_windows(account.game_exe.parent) if launch is None else []:
            log(f"game window: {line}")
        (kill or kill_game)()
        sleep(5)
    return reason


def run_task(okww_path: Path, account: Account, task: str, timeout: float, log: Callable[[str], None],
             console_log: Path, progress: Progress | None = None,
             on_failure: Callable[[], None] | None = None, python: str = sys.executable) -> Outcome:
    """One attempt: fresh game, one ok-ww task, clean-up. Never raises for task failures.

    We start the game and wait for its window before ok-ww starts. ok-ww launches a second
    game if it finds no window, and it gives up after 120 s, which a poor connection can exceed.
    """
    outcome = Outcome()
    progress = progress or Progress(GAME_CLIENT)
    kill_stray_okww(python)
    kill_game()  # CN and global installs share process names; start from a known state
    time.sleep(3)
    outcome.error = start_game(account, log, progress)
    if outcome.error:
        for line in gamewin.describe_windows(account.game_exe.parent):
            log(f"game window: {line}")
        if on_failure is not None:
            on_failure()
        kill_game()
        return outcome
    def failed() -> None:  # while the game is still on screen
        for line in gamewin.describe_windows(account.game_exe.parent):
            log(f"game window: {line}")
        if on_failure is not None:
            on_failure()

    log(f"starting ok-ww task {task}")
    okscript.follow(okww_command(task, python), okww_path, okww_path / "logs", console_log,
                    lambda line: read_line(line, outcome), outcome, timeout, log, progress,
                    env=okww_environment(), on_failure=failed, name="ok-ww")
    kill_game()
    return outcome
