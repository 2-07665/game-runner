# Setup

This page sets up game-runner with Wuthering Waves, the first game. Other games reuse the same environment and the same `settings.toml`; their pages say what they add.

You need: Windows, the game, a working ok-ww checkout with its own `.venv`, [uv](https://docs.astral.sh/uv/), AUTO-MAS, and a Google Sheet with a service-account key file.

game-runner has its own small Python environment, so updates of ok-ww cannot disturb it. Make it once, in the game-runner folder (the checkout of this repository):

```
uv sync --locked
```

Use `uv run run.py ...` for manual commands. AUTO-MAS and the hooks keep using `.venv\Scripts\python.exe` directly. Run `uv sync --locked` again after pulling dependency changes.

ok-ww itself is started with the Python of its own `.venv`. Set `okww_python` in `settings.toml` only if it lives elsewhere.

1. Log in once in the game launcher for each server. game-runner reads stamina through that login.
2. In the game-runner folder, run setup and answer the questions:

   ```
   uv run run.py ww setup
   ```

   It writes `settings.toml` with the `[sheet]` and `[ww]` sections, copies the key file here and creates the empty log files AUTO-MAS asks for.
3. Check everything. This only reads; it starts nothing.

   ```
   uv run run.py ww check
   ```

4. See what a run would do, without doing it:

   ```
   uv run run.py ww run daily --account cn --dry-run
   ```

5. Add the scripts to AUTO-MAS: see [AUTO-MAS](auto-mas.md).

`settings.toml` and `service-account.json` hold secrets. Git ignores both. Do not share them.

## Other games

- For [Azur Promilia](azur-promilia.md), add `[ap]` from `settings.example.toml` and run `uv run run.py ap check`.
- For [Silver Palace](silver-palace.md), add `[sp]` and run `uv run run.py sp check`.
