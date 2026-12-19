"""How AUTO-MAS tells a run which account it is for.

One AUTO-MAS script can serve several accounts: each AUTO-MAS user keeps a copy of the
script's config file with one more line, ``account = <name>``. AUTO-MAS copies that file
over ours before the user's run.
"""

from __future__ import annotations

from pathlib import Path

ACCOUNT_FILE = "automas.ini"
ACCOUNT_FILE_TEXT = (
    "; AUTO-MAS asks every General script for a \"config file\". Point its ConfigPath at this file.\n"
    "; One script can serve several accounts: give each AUTO-MAS user a copy of this file with one\n"
    "; more line, for example:  account = cn\n"
    "; AUTO-MAS copies that file here before the user's run. The runner reads the line and removes it.\n"
)


def take_account(path: Path, keep: bool = False) -> str | None:
    """The account name AUTO-MAS left in the file. The line is removed, so it cannot be used twice."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return None
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip().lower() == "account" and value.strip():
            if not keep:
                path.write_text(ACCOUNT_FILE_TEXT, encoding="utf-8", newline="\n")
            return value.strip()
    return None
