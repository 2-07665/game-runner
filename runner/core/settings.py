"""``settings.toml``: the one local file that describes this machine. It is never committed.

``[sheet]`` is shared. Each game reads its own table, such as ``[ww]`` or ``[ap]``.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .. import ROOT


class SettingsError(RuntimeError):
    """The settings file is missing or wrong. The message says what to fix."""


@dataclass(frozen=True)
class SheetSettings:
    id: str = ""
    service_account_file: Path | None = None


def settings_path(explicit: str | os.PathLike | None = None) -> Path:
    return Path(explicit).expanduser().resolve() if explicit else ROOT / "settings.toml"


def load_toml(explicit: str | os.PathLike | None = None) -> tuple[dict, Path]:
    path = settings_path(explicit)
    if not path.is_file():
        raise SettingsError(f"Settings file not found: {path}. Copy settings.example.toml to settings.toml and fill it in")
    try:
        return tomllib.loads(path.read_text(encoding="utf-8-sig")), path
    except tomllib.TOMLDecodeError as exc:
        raise SettingsError(f"{path} is not valid TOML: {exc}") from exc


def game_table(data: dict, game: str) -> dict:
    table = data.get(game)
    if not isinstance(table, dict) or not table:
        raise SettingsError(f"settings.toml: the [{game}] section is missing")
    return table


def sheet_settings(data: dict, root: Path, game: dict | None = None) -> SheetSettings:
    """The shared ``[sheet]``. A game may name another spreadsheet with ``sheet_id`` in its own table."""
    sheet = data.get("sheet") or {}
    key_file = str(sheet.get("service_account_file") or "").strip()
    sheet_id = str((game or {}).get("sheet_id") or sheet.get("id") or "").strip()
    return SheetSettings(sheet_id, resolve(root, key_file) if key_file else None)


def resolve(root: Path, value: str) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else (root / path).resolve()
