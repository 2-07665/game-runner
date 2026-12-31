"""Black screen for the AUTO-MAS queues: ``python run.py curtain start|stop [queue]``.

The display has to stay on while a queue runs, because modern standby slows programs down or
pauses them. The curtain covers it instead: a black window on top of everything that lets clicks
through and is left out of screen captures, with the backlight at its lowest level.

Each running queue has a marker file in ``state/curtain``; the curtain closes when none is left.
It also closes on Ctrl+Alt+F12, when AUTO-MAS has had no running task for two minutes, or after
MAX_HOURS. It does not run in the .venv's python.exe,
because AUTO-MAS ends every process of that file.
"""

from __future__ import annotations

import ctypes
import json
import subprocess
import sys
import threading
import time
import urllib.request
from ctypes import wintypes as w
from datetime import datetime
from pathlib import Path

from .wake import wake_display

ROOT = Path(__file__).resolve().parents[2]
MARKERS = ROOT / "state" / "curtain"
BRIGHTNESS = ROOT / "state" / "curtain-brightness.txt"
LOG = ROOT / "logs" / "curtain.log"
SNAPSHOT = "http://127.0.0.1:36163/api/dispatch/runtime-snapshot"
MAX_HOURS = 8
IDLE_SECONDS = 120


def main(argv: list[str]) -> int:
    command, name = (argv + ["", ""])[:2]
    name = "".join(c for c in name if c.isalnum()) or "manual"
    if sys.platform != "win32" or command not in ("start", "stop", "run"):
        print("usage: python run.py curtain <start|stop> [queue]", file=sys.stderr)
        return 2
    if command == "run":
        return _run(test="--test" in argv)
    if command == "stop":
        (MARKERS / name).unlink(missing_ok=True)
        return 0
    MARKERS.mkdir(parents=True, exist_ok=True)
    (MARKERS / name).touch()
    # the real pythonw.exe: the one uv puts in .venv opens a console window
    args = [str(Path(sys.base_prefix) / "pythonw.exe"), str(ROOT / "run.py"), "curtain", "run", *argv[2:]]
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    null = subprocess.DEVNULL  # AUTO-MAS waits for a hook's output pipe to close
    subprocess.Popen(args, cwd=ROOT, stdin=null, stdout=null, stderr=null, creationflags=flags, close_fds=True)
    return 0


def _log(text: str) -> None:
    try:
        LOG.parent.mkdir(exist_ok=True)
        with LOG.open("a", encoding="utf-8") as file:
            file.write(f"{datetime.now()} {text}\n")
    except OSError:
        pass


def _run(test: bool = False) -> int:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = w.HANDLE
    kernel32.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    mutex = kernel32.CreateMutexW(None, False, "Local\\GameRunnerCurtain")
    # Wait a little: a curtain that is just closing may hold it. A running one keeps it, and one is enough.
    if kernel32.WaitForSingleObject(mutex, 5000) not in (0, 0x80):  # 0x80: its last owner was killed
        return 0
    if not _markers():  # the queue ended while this process was starting
        return 0
    window = None
    try:
        window = _Window()
        _dim()
        watch = _Watch(test)
        watch.start()
        _log("on")
        end = time.monotonic() + MAX_HOURS * 3600
        while True:
            window.pump()
            if window.hotkey:
                reason = "hotkey"
            elif not _markers():
                reason = "queue ended"
            elif watch.idle:
                reason = "AUTO-MAS has no running task"
            elif time.monotonic() > end:
                reason = f"still on after {MAX_HOURS} h"
            else:
                window.cover()
                time.sleep(0.25)
                continue
            break
        if reason != "queue ended":
            for marker in _markers():
                marker.unlink(missing_ok=True)
        _log(f"off; {reason}")
        return 0
    except Exception as exc:
        _log(f"failed: {type(exc).__name__}: {exc}")
        return 1
    finally:
        _restore_brightness()
        if window:
            window.close()


def _markers() -> list[Path]:
    return list(MARKERS.iterdir()) if MARKERS.is_dir() else []


class _Watch(threading.Thread):
    """Wakes the display, keeps it on while this thread lives, and notices when AUTO-MAS is done."""

    def __init__(self, test: bool):
        super().__init__(daemon=True)
        self.test, self.idle = test, False

    def run(self) -> None:
        wake_display(_log)
        busy = time.monotonic()
        while not self.idle:
            time.sleep(15)
            try:
                with urllib.request.urlopen(SNAPSHOT, timeout=5) as reply:
                    if json.load(reply).get("tasks"):
                        busy = time.monotonic()
            except (OSError, ValueError):
                pass
            self.idle = not self.test and time.monotonic() - busy > IDLE_SECONDS


class _Window:
    def __init__(self):
        self.hotkey = False
        self.user32 = u = ctypes.WinDLL("user32", use_last_error=True)
        u.SetProcessDpiAwarenessContext.argtypes = [w.HANDLE]
        u.SetProcessDpiAwarenessContext(-4)  # real pixels on every monitor
        self.proto = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        u.DefWindowProcW.argtypes, u.DefWindowProcW.restype = [w.HWND, w.UINT, w.WPARAM, w.LPARAM], ctypes.c_ssize_t
        u.CreateWindowExW.restype = w.HWND
        u.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, *[ctypes.c_int] * 4, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
        u.SetWindowPos.argtypes = [w.HWND, w.HWND, *[ctypes.c_int] * 4, w.UINT]
        u.SetLayeredWindowAttributes.argtypes = [w.HWND, w.DWORD, w.BYTE, w.DWORD]
        u.SetWindowDisplayAffinity.argtypes = [w.HWND, w.DWORD]
        u.RegisterHotKey.argtypes = [w.HWND, ctypes.c_int, w.UINT, w.UINT]
        u.PeekMessageW.argtypes = [ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT]
        u.DispatchMessageW.argtypes = [ctypes.POINTER(w.MSG)]
        u.DestroyWindow.argtypes = [w.HWND]

        class WndClass(ctypes.Structure):
            _fields_ = [("style", w.UINT), ("proc", self.proto), ("a", ctypes.c_int), ("b", ctypes.c_int),
                        ("instance", w.HINSTANCE), ("icon", w.HANDLE), ("cursor", w.HANDLE), ("brush", w.HANDLE),
                        ("menu", w.LPCWSTR), ("name", w.LPCWSTR)]

        gdi32 = ctypes.WinDLL("gdi32")
        gdi32.GetStockObject.restype = w.HANDLE
        self.cls = WndClass(proc=self.proto(self._proc), brush=gdi32.GetStockObject(4), name="GameRunnerCurtain")  # 4: black
        u.RegisterClassW.argtypes = [ctypes.POINTER(WndClass)]
        u.RegisterClassW(ctypes.byref(self.cls))
        # layered, click-through, topmost, tool window, never activated; popup without a border
        self.hwnd = u.CreateWindowExW(0x80 | 0x80000 | 0x20 | 0x8 | 0x08000000, self.cls.name, "", 0x80000000,
                                      0, 0, 0, 0, None, None, None, None)
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        u.SetLayeredWindowAttributes(self.hwnd, 0, 254, 2)  # not fully opaque, so Windows never treats the game as hidden
        if not u.SetWindowDisplayAffinity(self.hwnd, 0x11):
            error = ctypes.WinError(ctypes.get_last_error())
            self.close()
            raise error  # it would black out the captures the scripts work from
        if not u.RegisterHotKey(self.hwnd, 1, 0x4003, 0x7B):
            _log("Ctrl+Alt+F12 is taken by another program")
        self.cover()

    def _proc(self, hwnd, message, wparam, lparam):
        if message == 0x0312:  # WM_HOTKEY
            self.hotkey = True
        return self.user32.DefWindowProcW(hwnd, message, wparam, lparam)

    def cover(self) -> None:
        x, y, width, height = (self.user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))  # all monitors
        self.user32.SetWindowPos(self.hwnd, -1, x, y, width, height, 0x50)  # topmost, shown, no activation

    def pump(self) -> None:
        message = w.MSG()
        while self.user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
            self.user32.DispatchMessageW(ctypes.byref(message))

    def close(self) -> None:
        self.user32.DestroyWindow(self.hwnd)


def _backlight(code: int, data: bytes) -> bytes:
    """One request to the laptop panel's backlight: (policy, level on AC, level on battery)."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = w.HANDLE
    kernel32.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    kernel32.DeviceIoControl.argtypes = [w.HANDLE, w.DWORD, w.LPVOID, w.DWORD, w.LPVOID, w.DWORD, w.LPVOID, w.LPVOID]
    kernel32.CloseHandle.argtypes = [w.HANDLE]
    handle = kernel32.CreateFileW(r"\\.\LCD", 0x80000000, 3, None, 3, 0, None)
    if handle == w.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        out, size = ctypes.create_string_buffer(3), w.DWORD()
        if not kernel32.DeviceIoControl(handle, code, data or None, len(data), out, 3, ctypes.byref(size), None):
            raise ctypes.WinError(ctypes.get_last_error())
        return out.raw
    finally:
        kernel32.CloseHandle(handle)


def _dim() -> None:
    try:
        if not BRIGHTNESS.exists():  # a curtain that was killed left the real level there
            _, ac, battery = _backlight(0x230498, b"")
            BRIGHTNESS.write_text(f"{ac} {battery}", encoding="utf-8")
        _backlight(0x23049C, bytes([3, 0, 0]))
    except OSError as exc:
        _log(f"brightness left as it is: {exc}")


def _restore_brightness() -> None:
    try:
        ac, battery = map(int, BRIGHTNESS.read_text(encoding="utf-8").split())
        _backlight(0x23049C, bytes([3, ac, battery]))
        for _ in range(20):  # it takes effect a moment later; until then the next curtain would read the old level
            if _backlight(0x230498, b"")[1:] == bytes([ac, battery]):
                break
            time.sleep(0.1)
        BRIGHTNESS.unlink()
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as exc:
        _log(f"could not restore the brightness: {exc}")
