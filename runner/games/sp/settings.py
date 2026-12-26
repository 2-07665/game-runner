"""Local paths and Sheet settings for Silver Palace."""

from dataclasses import dataclass, field
from pathlib import Path

from ...core import settings as core


@dataclass(frozen=True)
class Settings:
    root: Path
    oksp_path: Path
    oksp_python: Path
    sheet: core.SheetSettings = core.SheetSettings()
    config_tab: str = "SP_Config"
    runs_tab: str = "SP_Runs"
    discord_webhook: str = field(default="", repr=False)

    @property
    def log_dir(self) -> Path:
        return self.root / "logs"


def load(explicit: str | None = None) -> Settings:
    data, path = core.load_toml(explicit)
    sp = core.game_table(data, "sp")
    folder = str(sp.get("oksp_path") or "").strip()
    if not folder:
        raise core.SettingsError("settings.toml [sp]: oksp_path is required")
    project = core.resolve(path.parent, folder)
    python = str(sp.get("oksp_python") or "").strip()
    return Settings(path.parent, project,
                    core.resolve(path.parent, python) if python else project / ".venv" / "Scripts" / "python.exe",
                    core.sheet_settings(data, path.parent, sp),
                    str(sp.get("config_tab") or "SP_Config").strip(),
                    str(sp.get("runs_tab") or "SP_Runs").strip(),
                    discord_webhook=str(sp.get("review_webhook") or "").strip())
