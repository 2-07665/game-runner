# Maintaining game-runner

How to use game-runner is in the other pages of this folder. This page is for changing it. Most of it is about Wuthering Waves, the first game; Azur Promilia has its own section near the end.

## Tests

Run from the repository folder, with game-runner's own Python:

```
.venv\Scripts\python.exe -m unittest discover -s tests
```

The tests use no network, no game and no real Sheet.

## Map

| File | Job |
| --- | --- |
| `run.py` | Entry point: `python run.py <game> <command>` |
| `runner/core/runlog.py` | The log and the final-line contract; each game has its own tag |
| `runner/core/sheet.py` | Sheet tabs of label and value pairs, result rows |
| `runner/core/overlay.py` | Writes keys into a script's `configs/*.json`, restores them after |
| `runner/core/process.py` | Follows a script's log files, stops programs, takes the failure screenshot |
| `runner/core/progress.py` | Progress lines while the game is alive and using CPU |
| `runner/core/wake.py` | Turns the screen on before a run and keeps it on, because Windows slows programs down in modern standby |
| `runner/core/curtain.py` | Black, click-through window for the time a queue runs (`run.py curtain start\|stop`). Not in the queue hooks yet: waiting for a test with a game |
| `runner/core/automas.py` | Reads the account AUTO-MAS left in `automas.ini` |
| `runner/core/settings.py` | Loads `settings.toml`: the shared `[sheet]` and one table per game |
| `runner/core/okscript.py` | Runs one task of an ok-script project and follows its log until it ends, fails or times out |
| `runner/games/ww/cli.py` | Commands: `run`, `stamina`, `check`, `setup` |
| `runner/games/ww/run.py` | One run from start to final line |
| `runner/games/ww/stamina.py` | Stamina prediction and the burn decision |
| `runner/games/ww/weekly.py` | Game-week boundaries, `state/weekly.json` |
| `runner/games/ww/launcher.py` | The game launcher's API: cached login, roles, stamina |
| `runner/games/ww/status.py` | Stamina and daily points: launcher API first, Kuro BBS second |
| `runner/games/ww/sheet.py` | The WW Sheet labels and the Runs header |
| `runner/games/ww/overlay.py` | Which ok-ww config keys each task sets |
| `runner/games/ww/okww.py` | Starts the game and ok-ww, reads the ok-ww log, kills on failure |
| `runner/games/ww/gamewin.py` | Finds the game window and the 网络异常 box, presses 重试 (Win32 only, no OCR) |
| `runner/games/ww/checks.py`, `setup_cmd.py`, `settings.py` | `check`, `setup`, the `[ww]` settings |
| `runner/games/ap/` | Azur Promilia: `cli.py`, `run.py`, `okap.py` (ok-ap driver and log lines), `sheet.py` (labels and options), `settings.py`, `apap.py` (runs an APAP-NEXT workflow) |
| `runner/update.py` | Moves the script checkouts to their newest stable tag |
| `hooks/` | PowerShell files AUTO-MAS runs before and after tasks and queues |

`runner/core` knows nothing about any game. A game folder may import from `core`, never from another game.

## Contracts that must not break

- The last log line is `WWRUN_SUCCESS …` or `WWRUN_FAILURE <reason>`, written exactly once. No earlier line may contain either word.
- Each log line starts with a 26-character timestamp, `%Y-%m-%d %H:%M:%S.%f`.
- ok-ww config files are restored after every run. If a run was killed, the next run restores them first (`state/overlay-backup`).
- No secret is printed: no token, key, role id or oauth code.
- game-runner imports nothing from ok-ww or ok-script. It only runs ok-script's own command, `python -m ok run_task <Task> -e -c wwrunner_okww_config:config`, with the Python of ok-ww's `.venv`, and reads the log.
- game-runner's packages live in its own `.venv`, never in ok-ww's. ok-ww's `.venv` is synced exactly on every update, which removes anything ok-ww does not ask for.
- `runner/games/ww/okww_hook/wwrunner_okww_config.py` is the one file that runs inside ok-ww. It takes ok-ww's `config.py` and removes the `WGC_HDR` capture method.
- Success is decided by ok-ww's log. The stamina API can be 5 minutes or more behind the game, so it is only used before a run.

## ok-ww log lines we depend on

ok-ww may change its wording. When a run misbehaves after an ok-ww update, check these in `okww.read_line`.

| Line | Used for |
| --- | --- |
| `TaskExecutor:<task> exception stopped` | Task failed |
| `GardenTask:Garden finished:` | Weekly task done |
| `ok:start error … Start task failed` (ok-ww then exits with code 0) | Start failed |
| `Successfully Executed Task, Exiting Game and App!` | Task done: this decides success |
| `info_set current_stamina N` / `info_set back_up_stamina N` | The stamina the game showed before each spend, for the Sheet row |
| `current stamina: N not enough to continue` / `current stamina: N must_use completed…` | The stamina left after the last spend, for the Sheet row |
| `info_set Error …` / `info_set 错误 …` | Warnings, gives `needs review` |

A missing "task done" line fails the run.

## Game start

game-runner starts the game and waits for a full-size `UnrealWindow` of the client before it starts ok-ww.
If ok-ww starts first and sees no window, it launches a second game and gives up after 120 s.
The 网络异常 box is recognised by owner (a program in the account's game folder), small size and shape (about 2.1 wide per 1 high).
Seen on the CN client: a `#32770` dialog, 752x356 on a 2560x1600 screen, 20 to 30 s after launch.
重试 is at a fixed place in it (`gamewin.RETRY_AT`). If the game changes that box, adjust the numbers in `gamewin.py`.
The box comes from the game's login SDK and 重试 is a child window of it, so a click posted to the box does nothing.
After 重试 the game can stay on a black full-screen window (class `KuroProtocolBgWin`) and never open its real window. When that lasts 20 seconds, game-runner clicks the middle of it with the real mouse, up to 3 times, which makes the game start over; after that it closes the game and starts it again.
Each try presses the button another way: its "clicked" command to the box, then mouse messages to the button, then the real mouse pointer.
The log line of each try names the child window and the way used, so the next occurrence shows which way works.
If the box is still there after three tries, the game is closed and started again, up to three launches in one attempt.
On a failed start the log lists the game's windows with class and size.

## Clean-up

Every attempt closes the game before it starts and after it ends, pass or fail.
If AUTO-MAS stops game-runner at one of its time limits, ok-ww and the game are left running. The next attempt stops both before it starts (`okww.kill_stray_okww`, `kill_game`). After the last attempt, an AUTO-MAS after-task script on each user closes them.

## Rules worth knowing

- Stamina: 1 per 6 minutes up to 240, then backup 1 per 12 minutes up to 480.
- A run burns in units of 60 (Tacet) or 40 (others).
- ok-ww's standalone Tacet task starts when stamina plus backup is at least 60, and confirms the game's top-up from backup. ok-ww has no setting for this. So game-runner never starts a stamina run with less than one run of main stamina, not even with `--force`.
- The API shows new daily points and stamina only some minutes after the game closes.
- Week start is Monday 04:00 server time. Offsets are in `weekly.REGION_UTC_OFFSETS`.

## Game updates

ok-ww handles the game's update prompt (游戏即将重启) itself and starts the game again. Seen working on 2026-12-11; such a run takes a few minutes longer.

## Azur Promilia (ok-ap)

- ok-ap is started as `python main.py -t <TaskClass> -e` with the Python of its own `.venv`, in its own folder. The task is named by class: positions in ok-ap's task list change between versions. Tasks in ok-ap's `ok_tasks` folder and plugins in `ok_import` are started the same way.
- ok-ap starts the game. After a success `-e` closes the game and ok-ap. After a failure both stay open, so `okap.close_all` closes them; it also runs before every attempt.
- A new option for the Sheet is one line in `sheet.DAILY_OPTIONS`: label, config file, key, type.
- The final line is `APRUN_SUCCESS` or `APRUN_FAILURE <reason>`.

| ok-ap log line | Used for |
| --- | --- |
| `Successfully Executed Task, Exiting Game and App!` | Task done |
| `TaskExecutor:<task> exception stopped` | Task failed |
| `waiting for game to start timed out`, `do_start exception` | Game start failed |
| `以下任务未完成或失败: [...]` | 一键日常 finished but parts did not: counted as a failure |
| `任务失败标记 \| <part>: <reason>` | Reason, for the Sheet row |
| `info_set 已击败首领 N`, `以下首领未能完成: …`, `发现特殊奇波，跳过首领 …` (our world boss plugin) | Kill count, unfinished bosses and special sightings for the Sheet row |

### APAP-NEXT workflows

- Login (`okap.login`): ok-ap runs `ClaimDailyTask` without `-e`, so the game stays open. It logs no "finished" line then; the task counts as done when its last line is `Page arrived: page_main` and the log stays quiet for 30 seconds. ok-ap is then stopped without its child, the game.
- Workflow (`apap.py`): `APAP-NEXT.exe --run <workflow> --exit --result state/apap-result.json`. The process ends with the workflow. The result file decides: `done` and `partial` are a success, `failed`, `stopped`, `busy` and `notStarted` a failure. The options are described in APAP-NEXT's `docs/使用与验收.md`.
- Ending that process does not stop the workflow, so `ap close` closes the APAP-NEXT window too.

## Other things worth knowing

- AUTO-MAS stops every process that runs a script's `python.exe` when an attempt starts. All scripts here share one `.venv`, so do not run anything else from it while a queue is active.
- `python run.py update` syncs each script's `.venv` exactly. Nothing of ours may live in those.

## Adding a game

Make `runner/games/<name>/` with a `cli.py` that has `main(argv)`, and add the name to `GAMES` in `run.py`. Use `runner/games/ap` as the pattern for an ok-script project. Give it its own final-line tag, its own `[name]` table in `settings.toml` and its own Sheet tabs.

## Where the code came from

- The stamina, weekly and Sheet logic was ported from ok-ww-automator (GPL-3.0).
- `runner/games/ww/launcher.py` was written for game-runner. What it knows about the launcher API comes from the ww-api project, by the same author.
- game-runner itself is GPL-3.0.
