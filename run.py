"""Entry point: ``python run.py <game> <command>``, for example ``python run.py ww run daily``.

``python run.py update`` moves the game scripts to their newest stable release.

Works from any working directory, without installing the package.
"""

import importlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

GAMES = ("ww", "ap", "sp")


def main(argv: list[str]) -> int:
    if argv and argv[0] == "update":
        return importlib.import_module("runner.update").main(argv[1:])
    if not argv or argv[0] not in GAMES:
        print(f"usage: python run.py <{'|'.join(GAMES)}> <command> ...   or   python run.py update", file=sys.stderr)
        return 2
    return importlib.import_module(f"runner.games.{argv[0]}.cli").main(argv[1:])


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
