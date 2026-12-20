"""The Azur Promilia tabs: task switches, ok-ap options, the runs header.

A switch that is missing or empty counts as on. An option that is missing or empty
is left as it is in ok-ap, so the Sheet only needs the options you want to control.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ...core.overlay import Changes
from ...core.sheet import SheetError, parse_bool, parse_cells

# mode -> (label of the on/off switch, label of the skip-once switch)
SWITCHES = {
    "daily": ("日常任务", "日常跳过一次"),
    "extra": ("锄大地任务", "锄大地跳过一次"),
    "kibo": ("奇波巡游任务", "巡游跳过一次"),
}
# Sheet label -> (ok-ap config file, key in it, type). The label is ok-ap's own name of the option.
DAILY_OPTIONS: dict[str, tuple[str, str, type]] = {
    "家园每日": ("DailyTask.json", "家园每日", bool),
    "委托每日": ("DailyTask.json", "委托每日", bool),
    "每日收菜": ("DailyTask.json", "每日收菜", bool),
    "自动孵蛋": ("HomeDailyTask.json", "自动孵蛋", bool),
    "自动买种子": ("HomeDailyTask.json", "自动买种子", bool),
    "自动添加种子": ("HomeDailyTask.json", "自动添加种子", bool),
    "孵化带特殊标志的蛋": ("HomeIncubateTask.json", "孵化带特殊标志的蛋", bool),
    "选择委托": ("CommissionDailyTask.json", "选择委托", str),
    "使用游戏内自动战斗": ("CommissionDailyTask.json", "使用游戏内自动战斗", bool),
    "删除已读邮件": ("ClaimDailyTask.json", "删除已读邮件", bool),
}
EXTRA_OPTIONS: dict[str, tuple[str, str, type]] = {  # for our world boss plugin
    "新芽山谷地图等级": ("WorldBossTask.json", "新芽山谷地图等级", int),
    "弗利斯城邦地图等级": ("WorldBossTask.json", "弗利斯城邦地图等级", int),
    "每个首领最多击败次数": ("WorldBossTask.json", "每个首领最多击败次数", int),
}
OPTIONS = {"daily": DAILY_OPTIONS, "extra": EXTRA_OPTIONS, "kibo": {}}
# Labels that only help the person fill the tab in, e.g. the category that narrows the 选择委托 dropdown.
HELPER_LABELS = {"委托类别"}
RUNS_HEADER = ["时间", "任务", "结果", "用时(分)", "说明"]


@dataclass
class SheetConfig:
    enabled: bool = True
    skip_once: bool = False
    changes: Changes = field(default_factory=dict)  # ok-ap config keys to set for this run


def parse_config(rows: list[list[Any]], mode: str) -> SheetConfig:
    cells = parse_cells(rows)

    def value(label: str, kind: type, default: Any = None) -> Any:
        raw = cells[label].value if label in cells else ""
        if raw == "":
            return default
        try:
            return parse_bool(raw) if kind is bool else kind(raw)
        except ValueError:
            raise SheetError(f"Config 表 {label} 的值无效: {raw!r}") from None

    enable, skip = SWITCHES[mode]
    config = SheetConfig(value(enable, bool, True), value(skip, bool, False))
    for label, (file, key, kind) in OPTIONS[mode].items():
        chosen = value(label, kind)
        if chosen is not None:
            config.changes.setdefault(file, {})[key] = chosen
    return config


def known_labels() -> set[str]:
    return ({label for pair in SWITCHES.values() for label in pair}
            | {label for options in OPTIONS.values() for label in options} | HELPER_LABELS)
