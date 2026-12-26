"""Silver Palace daily switches and run history."""

from dataclasses import dataclass

from ...core.sheet import parse_labels

SKIP_ONCE = "日常跳过一次"
RUNS_HEADER = ["时间", "任务", "结果", "用时(分)", "说明"]


@dataclass
class SheetConfig:
    enabled: bool = True
    skip_once: bool = False


def parse_config(rows: list[list]) -> SheetConfig:
    return parse_labels(rows, {"日常任务": "enabled", SKIP_ONCE: "skip_once"}, SheetConfig())
