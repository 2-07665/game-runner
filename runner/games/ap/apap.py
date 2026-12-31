"""Run one saved workflow of APAP-NEXT through its command line, and judge the result file it writes.

APAP-NEXT does the game work, its own retries and the report message. It does not start the game: ok-ap logs in first.
"""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from typing import Callable

from ...core.process import kill_images
from ...core.progress import Progress
from .okap import GAME_PROCESSES

EXE = "APAP-NEXT.exe"


def command(apap_path: Path, workflow: str, result: Path) -> list[str]:
    return [str(apap_path / EXE), "--run", workflow, "--exit", "--result", str(result)]


def close() -> None:
    kill_images((EXE,))


def run_workflow(apap_path: Path, workflow: str, result: Path, log: Callable[[str], None]) -> tuple[bool, str]:
    """Start the workflow and wait until it ends; AUTO-MAS limits the time. Returns (ok, summary)."""
    result.parent.mkdir(parents=True, exist_ok=True)
    result.unlink(missing_ok=True)  # APAP-NEXT leaves an old file in place when it cannot write a new one
    log(f"starting APAP-NEXT workflow {workflow}")
    try:
        process = subprocess.Popen(command(apap_path, workflow, result), cwd=str(apap_path), stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        return False, f"APAP-NEXT 无法启动: {exc}"
    progress = Progress(GAME_PROCESSES[0])
    while process.poll() is None:
        if note := progress.poll(time.monotonic()):
            log(note)
        time.sleep(1)
    try:
        data = json.loads(result.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return False, f"APAP-NEXT 没有写出结果（退出码 {process.returncode}）"
    for step in data.get("steps") or []:
        log(f"APAP-NEXT {step.get('category')} {step.get('routeId')}: {step.get('status')} {step.get('error') or ''}")
    return judge(data)


def judge(data: dict) -> tuple[bool, str]:
    """A workflow that ended with some steps failed or skipped still counts, with a note. One where no step got anywhere fails."""
    status = data.get("status")
    counts = f"完成 {data.get('succeeded') or 0}，失败 {data.get('failed') or 0}，跳过 {data.get('skipped') or 0}"
    if status == "done":
        return True, counts
    if status == "partial":
        useful = any(step.get("status") in ("task.done", "task.partial") for step in data.get("steps") or [])
        return useful, f"部分完成: {counts}"
    return False, f"APAP-NEXT {status}: {data.get('message') or data.get('error') or '未知错误'}"
