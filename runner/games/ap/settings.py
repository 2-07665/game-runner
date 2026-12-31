"""The ``[ap]`` part of ``settings.toml``."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from ...core import settings as core
from ...core.settings import SettingsError, SheetSettings


@dataclass(frozen=True)
class Settings:
    path: Path
    okap_path: Path
    okap_python: Path
    sheet: SheetSettings
    config_tab: str = "AP_Config"
    runs_tab: str = "AP_Runs"
    extra_task: str = ""  # class name of the ok-ap task that ``run extra`` starts
    apap_path: Path | None = None  # the APAP-NEXT folder, for ``run apap``
    apap_workflow: str = ""  # the workflow saved in APAP-NEXT that ``run apap`` starts

    @property
    def root(self) -> Path:
        return self.path.parent

    @property
    def log_dir(self) -> Path:
        return self.root / "logs"

    @property
    def state_dir(self) -> Path:
        return self.root / "state"


def load(explicit: str | os.PathLike | None = None) -> Settings:
    return parse(*core.load_toml(explicit))


def parse(data: dict, path: Path) -> Settings:
    root = path.parent
    ap = core.game_table(data, "ap")
    okap = str(ap.get("okap_path") or "").strip()
    if not okap:
        raise SettingsError("settings.toml [ap]: okap_path is required (the ok-ap folder)")
    okap_path = core.resolve(root, okap)
    python = str(ap.get("okap_python") or "").strip()
    return Settings(
        path=path,
        okap_path=okap_path,
        okap_python=core.resolve(root, python) if python else okap_path / ".venv" / "Scripts" / "python.exe",
        sheet=core.sheet_settings(data, root, ap),
        config_tab=str(ap.get("config_tab") or "AP_Config").strip(),
        runs_tab=str(ap.get("runs_tab") or "AP_Runs").strip(),
        extra_task=str(ap.get("extra_task") or "").strip(),
        apap_path=core.resolve(root, str(ap["apap_path"]).strip()) if ap.get("apap_path") else None,
        apap_workflow=str(ap.get("apap_workflow") or "").strip(),
    )
