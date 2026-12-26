"""Silver Palace daily switches and run history."""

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
RUNS_HEADER = ["时间", "任务", "结果", "用时(分)", "说明"]


@dataclass
class SheetConfig:
    enabled: bool = True
    skip_once: bool = False
    training: str = ""
    category: str = ""
    dungeon: str = ""

    def training_changes(self) -> tuple[Changes, str]:
        if not self.training and not self.category and not self.dungeon:
            return {}, ""
        disabled = {"DailyUnifiedTask.json": {"自动历练": False}}
        try:
            if self.training and not parse_bool(self.training):
                return disabled, ""
        except ValueError:
            return disabled, "自动历练开关无效，本次跳过历练"
        options = {}
        if self.category or self.dungeon:
            if self.dungeon not in TRAINING.get(self.category, ()):
                return disabled, "历练类别与副本未选齐或不匹配，本次跳过历练"
            options.update({"历练目标": self.category, self.category: self.dungeon})
        if self.training:
            options["自动历练"] = True
        return {"DailyUnifiedTask.json": options}, ""


def parse_config(rows: list[list]) -> SheetConfig:
    return parse_labels(rows, {
        "日常任务": "enabled", SKIP_ONCE: "skip_once", "自动历练": "training",
        "历练类别": "category", "选择副本": "dungeon",
    }, SheetConfig())
