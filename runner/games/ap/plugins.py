"""Our own ok-ap plugins, kept as source in ``plugins/`` of this project.

ok-ap loads every folder in its ``ok_import`` folder at start. Before a run we make the
copy there equal to ours, so the source here is the only place to edit. ``ok_import`` is
ok-ap's place for plugins; nothing of ok-ap itself is changed, and its updates leave it alone.
"""

from __future__ import annotations

import filecmp
import shutil
from pathlib import Path

SKIP = shutil.ignore_patterns("__pycache__", "*.pyc")


def _same(ours: Path, theirs: Path) -> bool:
    if not theirs.is_dir():
        return False
    compare = filecmp.dircmp(ours, theirs, ignore=["__pycache__"])

    def equal(node: filecmp.dircmp) -> bool:
        if node.left_only or node.right_only or node.funny_files:
            return False
        _, mismatch, errors = filecmp.cmpfiles(node.left, node.right, node.common_files, shallow=False)
        return not mismatch and not errors and all(equal(sub) for sub in node.subdirs.values())

    return equal(compare)


def sync(source: Path, okap_path: Path, dry_run: bool = False) -> list[str]:
    """Copy each plugin folder that differs into ok-ap's ``ok_import``. Returns the names copied."""
    copied = []
    for ours in sorted(p for p in source.iterdir() if (p / "manifest.json").is_file()) if source.is_dir() else []:
        theirs = okap_path / "ok_import" / ours.name  # ok-ap wants the folder named like the manifest's file_name
        if _same(ours, theirs):
            continue
        if not dry_run:
            shutil.rmtree(theirs, ignore_errors=True)
            shutil.copytree(ours, theirs, ignore=SKIP)
        copied.append(ours.name)
    return copied
