"""The Wuthering Waves tabs: an account's Config labels, skip-once switches, the Runs header.

Labels are the Chinese names below. Missing labels use the defaults.
All results go to one tab, newest row on top, under the header ``RUNS_HEADER``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ...core import sheet as core
from ...core.sheet import SheetError, parse_cells, protect_row  # noqa: F401  (used through this module)


@dataclass
class SheetConfig:
    run_daily: bool = True
    skip_daily_once: bool = False
    run_stamina: bool = True
    skip_stamina_once: bool = False
    which_to_farm: str = "无音区"
    tacet_serial: int = 1
    forgery_serial: int = 1
    simulation_material: str = "贝币"
    run_nightmare: bool = False
    farm_tacet_discord_nest: bool = True
    farm_nightmare_purification: bool = True


# Sheet label -> SheetConfig field. The field's default decides the value type.
LABELS = {
    "日常任务": "run_daily",
    "日常跳过一次": "skip_daily_once",
    "体力任务": "run_stamina",
    "体力跳过一次": "skip_stamina_once",
    "刷什么": "which_to_farm",
    "无音区序号": "tacet_serial",
    "凝素领域序号": "forgery_serial",
    "模拟领域设置": "simulation_material",
    "刷声骸": "run_nightmare",
    "残象聚落": "farm_tacet_discord_nest",
    "梦魇祓除": "farm_nightmare_purification",
}
# Known labels that are notes for the reader. Unknown labels are never an error either.
IGNORED_LABELS = {
    "无音区设置", "无音区套装1", "无音区套装2",
    "凝素领域设置", "凝素领域武器类型", "凝素领域版本",
}
SKIP_ONCE_LABELS = {"daily": "日常跳过一次", "stamina": "体力跳过一次"}
RUNS_HEADER = ["时间", "账号", "任务", "结果", "用时(分)", "体力", "后备", "日常点数", "说明"]


def parse_config(rows: list[list[Any]]) -> SheetConfig:
    return core.parse_labels(rows, LABELS, SheetConfig())


def unknown_labels(rows: list[list[Any]]) -> list[str]:
    return sorted(set(parse_cells(rows)) - set(LABELS) - IGNORED_LABELS)


class SheetStore(core.SheetStore):
    def read_config(self, tab: str) -> SheetConfig:
        return parse_config(self.rows(tab))

    def clear_skip_once(self, tab: str, mode: str) -> None:
        self.set_value(tab, SKIP_ONCE_LABELS[mode], "FALSE")

    def add_run(self, tab: str, values: list[Any]) -> None:
        self.add_row(tab, values, RUNS_HEADER)
