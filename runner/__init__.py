"""game-runner: one short command per game, account and task, driven by AUTO-MAS."""

from pathlib import Path

__version__ = "0.2.0"
ROOT = Path(__file__).resolve().parent.parent  # the checkout: settings, logs and state live here
