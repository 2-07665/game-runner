"""Bring the PC out of standby before a run.

With modern standby, programs still run while the screen is off, but Windows slows them down.
A game started then can miss ok-script's login time limit.
"""

from __future__ import annotations

import sys
import time
from typing import Callable

ES_CONTINUOUS, ES_SYSTEM_REQUIRED, ES_DISPLAY_REQUIRED = 0x80000000, 0x1, 0x2
MOUSEEVENTF_MOVE = 0x1
VK_F15, KEYEVENTF_KEYUP = 0x7E, 0x2  # a key no program here uses
SETTLE_SECONDS = 10


def wake_display(log: Callable[[str], None] = print) -> None:
    """Turn the screen on and keep it on until this process ends. Never fails a run."""
    if sys.platform != "win32":
        return
    import ctypes

    try:
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        kernel32.SetThreadExecutionState.argtypes = [ctypes.c_uint]
        kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED)
        idle = _idle_seconds(ctypes)
        # The request above keeps a screen on but does not turn it on. Input does:
        # a simulated key press ended standby on 2026-12-31; the mouse alone is unproven.
        user32.mouse_event(MOUSEEVENTF_MOVE, 1, 0, 0, 0)
        user32.mouse_event(MOUSEEVENTF_MOVE, -1 & 0xFFFFFFFF, 0, 0, 0)
        user32.keybd_event(VK_F15, 0, 0, 0)
        user32.keybd_event(VK_F15, 0, KEYEVENTF_KEYUP, 0)
        if idle >= 60:
            log(f"PC was idle for {idle // 60} min; woke the screen, waiting {SETTLE_SECONDS} s")
            time.sleep(SETTLE_SECONDS)
    except Exception as exc:
        log(f"could not wake the screen: {type(exc).__name__}: {exc}")


def _idle_seconds(ctypes) -> int:
    class LastInput(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

    info = LastInput(ctypes.sizeof(LastInput))
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info))
    return ((ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) // 1000
