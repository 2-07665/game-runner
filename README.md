# game-runner

Runs game automation scripts one task at a time under [AUTO-MAS](https://github.com/AUTO-MAS-Project/AUTO-MAS), with switches in a Google Sheet and one result row per run.

AUTO-MAS does the schedule, the retries, the notifications and the shutdown.
game-runner does one job per call: read the switches, decide, run the task, check the result in the script's log, write one row to the Sheet, and end its own log with a success or failure line that AUTO-MAS reads.

| Game | Script | Tasks | Page |
| --- | --- | --- | --- |
| Wuthering Waves (`ww`) | [ok-ww](https://github.com/ok-oldking/ok-wuthering-waves) | daily, stamina, weekly; CN and global accounts | [docs/wuthering-waves.md](docs/wuthering-waves.md) |
| Azur Promilia (`ap`) | [ok-ap](https://github.com/longer-sausage/ok-ap), [AzurPromilia-AutoPilot](https://github.com/xeKapw/AzurPromilia-AutoPilot) | daily, world bosses (our own plugin), special kibo scan | [docs/azur-promilia.md](docs/azur-promilia.md) |
| Silver Palace (`sp`) | [ok-sp](https://github.com/Xicheng-Z/ok-sp) | daily with Sheet switches | [docs/silver-palace.md](docs/silver-palace.md) |

```
uv sync --locked
uv run run.py ww run daily
uv run run.py ap run daily
uv run run.py sp run daily
uv run run.py update
```

Every run command takes `--dry-run`, which shows what it would do and starts nothing.

## Documentation

- [Setup](docs/setup.md): what you need, the Python environment, `settings.toml`
- [AUTO-MAS](docs/auto-mas.md): the script fields, accounts, script updates, hooks
- [Wuthering Waves](docs/wuthering-waves.md): the Sheet tabs, what each task decides, when a run fails
- [Azur Promilia](docs/azur-promilia.md): the Sheet tab, our ok-ap plugins, the kibo scan
- [Maintaining](docs/maintaining.md): code map, contracts, log lines the runner depends on, adding a game

All settings for one machine are in `settings.toml`, with a section per game; `settings.example.toml` shows it. That file and the Google key file hold secrets and are ignored by git.

## Licence

GPL-3.0. See `LICENSE`.
