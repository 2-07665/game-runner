import json
from pathlib import Path

from src.data.lang import LangModule

from .world_boss_task import WorldBossTask as BaseWorldBossTask


class WorldBossTask(BaseWorldBossTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        path = Path(__file__).parent / "assets" / "lang" / "world_boss.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        localized = {key: values.get(self.lang.locale, values["zh_CN"]) for key, values in data.items()}
        self.lang.world_boss = LangModule(localized, data)
