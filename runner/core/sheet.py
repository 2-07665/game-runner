"""Google Sheet: read a tab of label/value pairs, set one value, add result rows.

A settings tab is a grid of label/value pairs in adjacent columns (A/B, C/D,
...). Each game says which labels it reads. Result rows go to a tab with the
newest row on top, under a header row.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

TRUE_VALUES = {"true", "1", "yes", "y", "是", "on"}
FALSE_VALUES = {"false", "0", "no", "n", "否", "off"}


class SheetError(RuntimeError):
    """The Sheet could not be opened, read, parsed or written."""


@dataclass(frozen=True)
class Cell:
    value: str
    row: int
    column: int  # column of the value, 1-based

    @property
    def a1(self) -> str:
        letters, column = "", self.column
        while column:
            column, remainder = divmod(column - 1, 26)
            letters = chr(65 + remainder) + letters
        return f"{letters}{self.row}"


def parse_cells(rows: list[list[Any]], *, only: str | None = None) -> dict[str, Cell]:
    """Map labels to adjacent cells, optionally scanning only for one switch."""
    cells: dict[str, Cell] = {}
    for row_number, row in enumerate(rows, start=1):
        for index in range(0, len(row), 2):
            label = _text(row[index])
            if not label or (only is not None and label != only):
                continue
            if label in cells:
                raise SheetError(f"Config 表有重复的标签: {label}")
            value = _text(row[index + 1]) if index + 1 < len(row) else ""
            cells[label] = Cell(value, row_number, index + 2)
    return cells


def parse_labels(rows: list[list[Any]], labels: dict[str, str], config: Any) -> Any:
    """Fill a dataclass from the tab. ``labels`` maps a Sheet label to a field; the field's default decides the type."""
    cells = parse_cells(rows)
    kinds = {f.name: type(getattr(config, f.name)) for f in fields(config)}
    for label, name in labels.items():
        raw = cells[label].value if label in cells else ""
        if raw == "":
            continue
        try:
            if kinds[name] is bool:
                value: Any = parse_bool(raw)
            elif kinds[name] is int:
                value = int(raw)
            else:
                value = raw
        except ValueError:
            raise SheetError(f"Config 表 {label} 的值无效: {raw!r}") from None
        setattr(config, name, value)
    return config


def parse_bool(raw: str) -> bool:
    text = raw.strip().lower()
    if text in TRUE_VALUES:
        return True
    if text in FALSE_VALUES:
        return False
    raise ValueError(raw)


def protect_row(values: list[Any]) -> list[str]:
    """Stop Sheets from reading log text as a formula; keep plain numbers."""
    row = []
    for value in values:
        text = "" if value is None else str(value)
        stripped = text.strip()
        if stripped.startswith(("=", "+", "-", "@")) and not re.fullmatch(r"[+-]?\d+(\.\d+)?", stripped):
            text = "'" + text
        row.append(text)
    return row


class SheetStore:
    """Thin wrapper over one spreadsheet. ``spreadsheet`` can be a fake in tests."""

    def __init__(self, spreadsheet: Any) -> None:
        self.spreadsheet = spreadsheet

    @classmethod
    def open(cls, sheet_id: str, key_file: Path | None) -> "SheetStore":
        if not sheet_id or key_file is None:
            raise SheetError("settings.toml: [sheet] id and service_account_file are required")
        if not key_file.is_file():
            raise SheetError(f"service account key file not found: {key_file}")
        try:
            import gspread
        except ImportError:
            raise SheetError("gspread is not installed: run uv sync --locked in the game-runner folder") from None
        try:
            return cls(gspread.service_account(filename=str(key_file)).open_by_key(sheet_id))
        except Exception as exc:
            raise SheetError(f"cannot open the spreadsheet: {type(exc).__name__}: {exc}") from exc

    def rows(self, tab: str) -> list[list[Any]]:
        return self._tab(tab).get_all_values()

    def set_value(self, tab: str, label: str, value: str) -> None:
        """Write the cell on the right of a label, e.g. to clear a skip-once switch."""
        cells = parse_cells(self.rows(tab), only=label)
        if label not in cells:
            raise SheetError(f"Config 表没有标签: {label}")
        self._tab(tab).update([[value]], cells[label].a1, value_input_option="USER_ENTERED")

    def add_row(self, tab: str, values: list[Any], header: list[str]) -> None:
        """Put a result row on top, under the header. An empty tab gets the header first."""
        sheet = self._tab(tab)
        if not any(cell for row in sheet.get_all_values() for cell in row):
            sheet.update([header], "A1", value_input_option="USER_ENTERED")
        sheet.insert_row(protect_row(values), index=2, value_input_option="USER_ENTERED")

    def _tab(self, tab: str) -> Any:
        try:
            return self.spreadsheet.worksheet(tab)
        except Exception as exc:
            raise SheetError(f"cannot open worksheet {tab!r}: {type(exc).__name__}: {exc}") from exc


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()
