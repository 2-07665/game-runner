# AUTO-MAS

[AUTO-MAS](https://github.com/AUTO-MAS-Project/AUTO-MAS) does the schedule, the retries, the notifications and the shutdown. This page says how to add game-runner's commands to it.

## Scripts

Add one **General** script per task. The table shows the Wuthering Waves daily task; the second table lists what differs for the others. Use forward slashes in the arguments.

| Field | Value |
| --- | --- |
| Script path | `.venv\Scripts\python.exe` in the game-runner folder |
| Arguments | `C:/path/to/game-runner/run.py ww run daily` |
| Config path | `automas.ini` in the game-runner folder, mode File |
| Config update | Never |
| Log path | `logs/daily.log` in the game-runner folder (`<task>.log`) |
| Log time format | `%Y-%m-%d %H:%M:%S.%f`, characters 1 to 26 |
| Success text | `WWRUN_SUCCESS` |
| Error text | `WWRUN_FAILURE` |
| Run as admin | Yes. ok-ww needs it to control the game. |

| Command | Log path | Success / error text | Notes |
| --- | --- | --- | --- |
| `ww run daily`, `stamina`, `weekly` | `logs/<task>.log` | `WWRUN_SUCCESS` / `WWRUN_FAILURE` | One AUTO-MAS user per account |
| `ap run daily` | `logs/ap-daily.log` | `APRUN_SUCCESS` / `APRUN_FAILURE` | |
| `ap run extra` | `logs/ap-extra.log` | same | One attempt |
| `ap run apap` | `logs/ap-apap.log` | same | Hard time limit 120 minutes |
| `sp run daily` | `logs/sp-daily.log` | `SPRUN_SUCCESS` / `SPRUN_FAILURE` | |
| `update` | `logs/update.log` | `UPDATE_SUCCESS` / `UPDATE_FAILURE` | First in the daily queue |

Set the hard time limit and log inactivity limit in AUTO-MAS for each game task. Standalone runs have no runner deadline. A forced stop can interrupt screenshots, Sheet writes and config restoration. Enable the after-task hook for each user.

## Accounts

Only Wuthering Waves has accounts.
AUTO-MAS tells game-runner which account to run through the config file.
Each user keeps its own copy of `automas.ini` with one more line, `account = cn`.
The copy lives in AUTO-MAS at `data/<script id>/<user id>/ConfigFile/automas.ini`.
AUTO-MAS copies it over `automas.ini` in the game-runner folder before that user's run. game-runner reads the line and removes it.
If the line is missing, the run fails at once and says so.

## Script updates

```
python run.py update
```

Moves ok-ww, ok-ap and ok-sp, as named in `settings.toml`, to their newest stable release tag and syncs their packages with uv. On a failure it goes back to the version before.
`[update]` in `settings.toml` can keep a script on one version or leave it alone; `settings.example.toml` shows how.
Put it first in the daily queue, so the games run on the new version.

## Discord review alerts

Set `review_webhook` separately under `[ww]` and `[sp]` in the local `settings.toml`. Each game sends one message per final 需检查 verdict with the game, task, WW account when applicable, start time, duration and reason. Dry runs and other verdicts send no review alerts. Missing configuration or delivery failures are logged without retrying the game. APAP-NEXT reports are set up in APAP-NEXT itself.

## Hooks

`hooks/` holds small PowerShell files for AUTO-MAS.

| File | Use |
| --- | --- |
| `Close-WutheringWaves.ps1`, `Close-AzurPromilia.ps1`, `Close-SilverPalace.ps1` | After-task hook of each user: nothing stays open, also when AUTO-MAS stopped a run at a time limit |
| `Heartbeat-Queue<N>-Start.ps1`, `-End.ps1` | Before and after a queue: ping [Healthchecks](https://healthchecks.io). Copy `heartbeat-urls.example.psd1` to `heartbeat-urls.psd1` and fill in the URLs. Those of queue 3 also start and stop the black screen; Ctrl+Alt+F12 lifts it |
| `Start-Snowbreak.ps1`, `Close-Snowbreak.ps1` | Start Snowbreak through Steam and wait for its window. After the task, close Snowbreak and ask Steam to exit even if it started with Windows. For a script AUTO-MAS runs itself |
