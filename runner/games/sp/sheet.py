"""Silver Palace daily switches and run history."""

import json
from dataclasses import dataclass

from ...core.overlay import Changes
from ...core.sheet import parse_bool, parse_labels

# ok-sp training_catalog.GROUPS, excluding the manual team setup in 重案回顾.
TRAINING = {
    "日常筹备": ("实战锻炼", "动机分析", "资金筹集"),
    "潜质探索": ("燃烧实验", "凝结实验", "电激实验", "重力实验", "辐射实验", "纯化实验", "腐化实验"),
    "行装整顿": ("狼王的狩猎", "督察的管制", "乱党的骚动", "滚石的炮火"),
    "手法积累": ("英雄的道路", "护卫的刚韧", "凶手的执意", "亡者的谕示", "救星的援手", "证人的裁决"),
}

SKIP_ONCE = "日常跳过一次"
MAX_TARGETS = 3
RUNS_HEADER = ["时间", "任务", "结果", "用时(分)", "说明"]


@dataclass
class SheetConfig:
    enabled: bool = True
    skip_once: bool = False
    training: str = ""
    selections: tuple[tuple[str, str], ...] = ()

    def training_changes(self) -> tuple[Changes, str]:
        if not self.training and not self.selections:
            return {}, ""
        disabled = {"DailyUnifiedTask.json": {"自动历练": False}}
        try:
            if self.training and not parse_bool(self.training):
                return disabled, ""
        except ValueError:
            return disabled, "自动历练开关无效，本次跳过历练"
        targets = []
        for category, dungeon in self.selections:
            if dungeon not in TRAINING.get(category, ()) or dungeon in targets:
                continue
            targets.append(dungeon)
            if len(targets) == MAX_TARGETS:
                break
        options = {}
        if targets:
            options["历练精力消耗"] = "全部消耗"
            options["_历练全部消耗清单"] = json.dumps(
                [{"target": name} for name in targets], ensure_ascii=False, separators=(",", ":"))
        if self.training:
            options["自动历练"] = True
        return ({"DailyUnifiedTask.json": options} if options else {}), ""


def parse_config(rows: list[list]) -> SheetConfig:
    config = parse_labels([row[:2] for row in rows], {
        "日常任务": "enabled", SKIP_ONCE: "skip_once", "自动历练": "training",
    }, SheetConfig())
    selections = []
    legacy = {}
    for row in rows:
        if not row:
            continue
        label = str(row[0]).strip()
        category = str(row[1]).strip() if len(row) > 1 else ""
        if label in ("历练类别", "选择副本"):
            legacy[label] = category
        if not label.startswith("副本 "):
            continue
        dungeon = str(row[2]).strip() if len(row) > 2 else ""
        if category or dungeon:
            selections.append((category, dungeon))
    if not selections and any(legacy.values()):
        selections.append((legacy.get("历练类别", ""), legacy.get("选择副本", "")))
    config.selections = tuple(selections)
    return config
