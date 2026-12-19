"""The ``[ww]`` part of ``settings.toml``: ok-ww and one section per account."""

from __future__ import annotations

import datetime as dt
import os
from dataclasses import dataclass, field
from pathlib import Path

from ...core import settings as core
from ...core.settings import SettingsError, resolve as _resolve

QUALITIES = ("sd", "hd", "uhd")
SERVERS = ("cn", "global")


@dataclass(frozen=True)
class WavesCredentials:
    """Optional login for the Kuro BBS (Waves) API. CN accounts only."""

    role_id: str
    token: str
    did: str


@dataclass(frozen=True)
class Account:
    name: str
    server: str  # launcher: "cn" or "global"
    region: str = ""  # e.g. "America"; empty means "the only role of this login"
    cuid: str = ""  # only needed when several launcher logins are cached
    game_exe: Path | None = None
    quality: str = "hd"
    config_sheet: str = "WW_Config"
    daily_time: dt.time | None = None  # time of the daily run: local, or UTC when it has a timezone
    utc_offset: float | None = None  # server timezone override for weekly resets
    waves: WavesCredentials | None = None


@dataclass(frozen=True)
class Settings:
    path: Path
    okww_path: Path
    okww_python: Path | None = None  # default: the python.exe of ok-ww's own .venv
    sheet_id: str = ""
    runs_tab: str = "WW_Runs"  # one results tab for all accounts and tasks
    service_account_file: Path | None = None
    accounts: dict[str, Account] = field(default_factory=dict)

    @property
    def root(self) -> Path:
        return self.path.parent

    @property
    def log_dir(self) -> Path:
        return self.root / "logs"

    @property
    def state_dir(self) -> Path:
        return self.root / "state"

    def account(self, name: str) -> Account:
        try:
            return self.accounts[name.lower()]
        except KeyError:
            known = ", ".join(sorted(self.accounts)) or "none"
            raise SettingsError(f"Unknown account {name!r}. Accounts in settings.toml: {known}") from None


def settings_path(explicit: str | os.PathLike | None = None) -> Path:
    return core.settings_path(explicit)


def load(explicit: str | os.PathLike | None = None) -> Settings:
    return parse(*core.load_toml(explicit))


def parse(data: dict, path: Path) -> Settings:
    root = path.parent
    ww = core.game_table(data, "ww")
    okww = str(ww.get("okww_path") or "").strip()
    if not okww:
        raise SettingsError("settings.toml [ww]: okww_path is required (the ok-wuthering-waves folder)")
    sheet = core.sheet_settings(data, root, ww)
    accounts = {
        name.lower(): _account(name.lower(), raw)
        for name, raw in (ww.get("accounts") or {}).items()
    }
    if not accounts:
        raise SettingsError("settings.toml: add at least one [ww.accounts.<name>] section")
    return Settings(
        path=path,
        okww_path=_resolve(root, okww),
        okww_python=_resolve(root, str(ww["okww_python"]).strip()) if ww.get("okww_python") else None,
        sheet_id=sheet.id,
        runs_tab=str(ww.get("runs_tab") or "WW_Runs").strip(),
        service_account_file=sheet.service_account_file,
        accounts=accounts,
    )


def parse_daily_time(text: str) -> dt.time:
    """"16:00" is local time. "21:00Z" is UTC, which is how AUTO-MAS keeps a queue time through daylight saving."""
    text = text.strip()
    if text[-1:].upper() == "Z":
        return dt.datetime.strptime(text[:-1].strip(), "%H:%M").time().replace(tzinfo=dt.timezone.utc)
    return dt.datetime.strptime(text, "%H:%M").time()


def _account(name: str, raw: dict) -> Account:
    where = f"settings.toml [ww.accounts.{name}]"
    server = str(raw.get("server") or "").strip().lower()
    if server not in SERVERS:
        raise SettingsError(f"{where}: server must be \"cn\" or \"global\"")
    quality = str(raw.get("quality") or "hd").strip().lower()
    if quality not in QUALITIES:
        raise SettingsError(f"{where}: quality must be sd, hd or uhd")
    daily_time = None
    if raw.get("daily_time"):
        try:
            daily_time = parse_daily_time(str(raw["daily_time"]))
        except ValueError:
            raise SettingsError(f"{where}: daily_time must look like \"16:00\" or \"21:00Z\"") from None
    waves = None
    if raw.get("waves"):
        w = raw["waves"]
        if not all(w.get(key) for key in ("role_id", "token", "did")):
            raise SettingsError(f"{where}.waves: role_id, token and did are all required")
        waves = WavesCredentials(str(w["role_id"]), str(w["token"]), str(w["did"]))
    game_exe = str(raw.get("game_exe") or "").strip()
    return Account(
        name=name,
        server=server,
        region=str(raw.get("region") or "").strip(),
        cuid=str(raw.get("cuid") or "").strip(),
        game_exe=Path(game_exe) if game_exe else None,
        quality=quality,
        config_sheet=str(raw.get("config_sheet") or "WW_Config"),
        daily_time=daily_time,
        utc_offset=float(raw["utc_offset"]) if raw.get("utc_offset") is not None else None,
        waves=waves,
    )
