# game-runner

Runs game automation scripts one task at a time under [AUTO-MAS](https://github.com/AUTO-MAS-Project/AUTO-MAS), with switches in a Google Sheet and one result row per run.

AUTO-MAS does the schedule, the retries, the notifications and the shutdown.
game-runner does one job per call: decide, run the task, check the result, write one row to the Sheet.

Games so far:

- `ww`: Wuthering Waves, through [ok-ww](https://github.com/ok-oldking/ok-wuthering-waves). Most of this page is about it.
- `ap`: Azur Promilia, through [ok-ap](https://github.com/longer-sausage/ok-ap). See [Azur Promilia](#azur-promilia) below.

All settings for this machine are in one file, `settings.toml`, with a section per game. `settings.example.toml` shows it.

```
python run.py ww run daily
python run.py ww run stamina
python run.py ww run weekly
```

AUTO-MAS says which account. For a run by hand, add `--account cn`.

Each call:

1. Reads your switches from the Sheet.
2. Reads stamina from the game launcher's API. For CN it can fall back to the Kuro BBS API.
3. Decides whether to run, and how much stamina to spend.
4. Writes your choices into ok-ww's config files. They are put back afterwards.
5. Starts the right game install, waits for the game window, then runs the ok-ww task.
6. Reads ok-ww's log to see whether the task finished, and what stamina the game showed.
7. Puts a row on top of the Sheet's results tab.
8. Ends its log with `WWRUN_SUCCESS` or `WWRUN_FAILURE <reason>`. AUTO-MAS reads that line.

## Setup

You need: Windows, the game, a working ok-ww checkout with its own `.venv`, [uv](https://docs.astral.sh/uv/), AUTO-MAS, and a Google Sheet with a service-account key file.

game-runner has its own small Python environment, so updates of ok-ww cannot disturb it. Make it once, in this folder:

```
uv venv --python 3.12
uv pip install -r requirements.txt
```

ok-ww itself is started with the Python of its own `.venv`. Set `okww_python` in `settings.toml` only if it lives elsewhere.

1. Log in once in the game launcher for each server. game-runner reads stamina through that login.
2. In this folder, run setup and answer the questions:

   ```
   .venv\Scripts\python.exe run.py ww setup
   ```

   It writes `settings.toml` with the `[sheet]` and `[ww]` sections, copies the key file here and creates the empty log files AUTO-MAS asks for.
3. Check everything. This only reads; it starts nothing.

   ```
   .venv\Scripts\python.exe run.py ww check
   ```

4. See what a run would do, without doing it:

   ```
   .venv\Scripts\python.exe run.py ww run daily --account cn --dry-run
   ```

5. Add the scripts to AUTO-MAS (next section).

`settings.toml` and `service-account.json` hold secrets. Git ignores both. Do not share them.

## AUTO-MAS

Add one **General** script per task, with one AUTO-MAS user per account. Use forward slashes in the arguments.

| Field | Value |
| --- | --- |
| Script path | `.venv\Scripts\python.exe` in this folder |
| Arguments | `C:/path/to/game-runner/run.py ww run daily` |
| Config path | `automas.ini` in this folder, mode File |
| Config update | Never |
| Log path | `logs/daily.log` in this folder (`<task>.log`) |
| Log time format | `%Y-%m-%d %H:%M:%S.%f`, characters 1 to 26 |
| Success text | `WWRUN_SUCCESS` |
| Error text | `WWRUN_FAILURE` |
| Run as admin | Yes. ok-ww needs it to control the game. |

AUTO-MAS tells game-runner which account to run through the config file.
Each user keeps its own copy of `automas.ini` with one more line, `account = cn`.
The copy lives in AUTO-MAS at `data/<script id>/<user id>/ConfigFile/automas.ini`.
AUTO-MAS copies it over `automas.ini` here before that user's run. game-runner reads the line and removes it.
If the line is missing, the run fails at once and says so.

## The Sheet

One spreadsheet. Each account has its own settings tab (`config_sheet` in `settings.toml`).
All accounts share one results tab, `WW_Runs` unless `runs_tab` says otherwise. Create these tabs yourself; game-runner does not create tabs.

A settings tab holds label and value pairs, side by side:

| Label | Meaning |
| --- | --- |
| 日常任务 | Run the daily task |
| 日常跳过一次 | Skip the next daily run. game-runner clears it after use. |
| 体力任务 | Run the stamina task |
| 体力跳过一次 | Skip the next stamina run. Cleared after use. |
| 刷什么 | What to farm: 无音区, 凝素领域 or 模拟领域 |
| 无音区序号, 凝素领域序号, 模拟领域设置 | Which one |
| 刷声骸, 残象聚落, 梦魇祓除 | Echo farming after the daily task |

If the Sheet cannot be read, the run goes on with defaults and says so in the log.

The results tab has this first row. game-runner writes it when the tab is empty:

| 时间 | 账号 | 任务 | 结果 | 用时(分) | 体力 | 后备 | 日常点数 | 说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |

Each run adds one row under it, so the newest run is on top.
体力, 后备 and 日常点数 are the values before the run. 说明 shows the stamina the game itself showed, such as `239→119→59`: before each spend, then what was left. 结果 is 成功, 跳过, 需检查 or 失败.

The daily task is skipped when the game's API already shows 100 daily points for today.

The stamina task only runs when stamina would overflow before the next daily run (`daily_time` in `settings.toml`).
`daily_time` is local time, or UTC with a `Z` at the end (`"21:00Z"`). AUTO-MAS keeps a queue time at the same UTC moment through daylight saving, so the UTC form stays in step with it.
`--force` runs anyway.

The weekly task runs until it has succeeded once in the game week. After that it ends at once, without a Sheet row. The week turns over on Monday 04:00 server time.

## When a run fails

Look here, in this order:

1. AUTO-MAS shows which account failed.
2. The last line of `logs/<task>.log` gives the reason.
3. The log names a screenshot in `screenshots/` when one was saved.
4. The top Sheet row has the same reason in the 说明 column.

Common reasons:

- **Cannot read stamina.** Open the game launcher and log in again.
- **网络异常 box, or timed out.** game-runner clicks 重试, clicks the black screen that can follow it, then starts the game again up to twice. If that still fails, AUTO-MAS retries by itself.
- **Anything else.** Run `python run.py ww check`, then the same command with `--dry-run`.

需检查 in the Sheet means the task finished but something looked off. AUTO-MAS counts it as a success.

## Azur Promilia

```
python run.py ap run daily     ok-ap's 一键日常 (DailyTask)
python run.py ap run extra     the ok-ap task named by extra_task in settings.toml
python run.py ap run kibo      the special kibo scan with AzurPromilia-AutoPilot
python run.py ap check
python run.py ap close         close the game, ok-ap and AutoPilot
```

ok-ap starts and closes the game itself. game-runner closes a game left over from an earlier attempt first, and closes everything after a failure.
Add `--dry-run` to see what a run would do, and `--force` to run although the Sheet says skip.

In AUTO-MAS, add a General script per task like the ones above, with these differences: arguments `C:/path/to/game-runner/run.py ap run daily`, log path `logs/ap-daily.log` (`ap-<task>.log`), success text `APRUN_SUCCESS`, error text `APRUN_FAILURE`. There are no accounts, so one AUTO-MAS user is enough and `automas.ini` needs no extra line.

The settings tab (`AP_Config`) uses the same label and value pairs:

| Label | Meaning |
| --- | --- |
| 日常任务, 锄大地任务, 奇波巡游任务 | Run this task (`daily`, `extra`, `kibo`). Empty means yes. |
| 日常跳过一次, 锄大地跳过一次, 巡游跳过一次 | Skip the next run. Cleared after use. |
| 委托类别 | Not read. It only narrows the 选择委托 dropdown in the Sheet. |
| 家园每日, 委托每日, 每日收菜 | Which parts 一键日常 runs |
| 自动孵蛋, 自动买种子, 自动添加种子, 孵化带特殊标志的蛋 | Options of 家园每日 |
| 选择委托, 使用游戏内自动战斗 | Options of 委托每日 |
| 删除已读邮件 | Option of 每日收菜 |
| 每个首领最多击败次数 | Option of the world boss plugin (`extra`) |

The option labels are ok-ap's own names. An option that is missing or empty in the Sheet stays as it is in ok-ap, so list only the ones you want to control from the Sheet. Options are written into ok-ap's config files for the run and put back afterwards.

The results tab (`AP_Runs`) gets one row per run: 时间, 任务, 结果, 用时(分), 说明.
A daily run fails when ok-ap reports parts as 未完成或失败, so AUTO-MAS tries again.

### Our own ok-ap plugins

`plugins/` holds ok-ap plugins that are maintained here, one folder each with a `manifest.json`. Before a run, game-runner copies a folder that differs into ok-ap's `ok_import` folder, which is where ok-ap loads plugins from. Edit them here, not there.

- `ok_ap_world_boss` (地图首领讨伐, class `WorldBossTask`): visits the map bosses. Set `extra_task = "WorldBossTask"`. A flying mount must be selected in the game. Bosses it could not finish are listed in the 说明 column; the run still counts as done. The time limit is `extra_minutes` in `[ap]`, 180 unless set.

### The special kibo scan

`run.py ap run kibo` lets ok-ap log in, then starts [AzurPromilia-AutoPilot](https://github.com/xeKapw/AzurPromilia-AutoPilot) without its window and has it patrol the maps saved in its own settings. It needs `apap_path` in `[ap]`, and administrator rights, which AUTO-MAS has.
At the end the finds go to a Discord channel as one message with a picture per find (`discord_webhook` in `[ap.kibo]`). A day without finds sends nothing unless `notify_when_empty` is true.
A map counts as done when AutoPilot has a result for it, also with skipped routes; the note says so. Only a map with no result fails the run.
Report pictures and every icon crop are kept in the `kibo` folder here.
`python run.py ap run kibo --report-only` sends the report of the last saved patrols again, marked 测试, without starting the game.
In AUTO-MAS give this script a hard time limit of 120 minutes; a scan takes about an hour.

## Script updates

```
python run.py update
```

Moves ok-ww and ok-ap, as named in `settings.toml`, to their newest stable release tag and syncs their packages with uv. On a failure it goes back to the version before.
`[update]` in `settings.toml` can keep a script on one version or leave it alone; `settings.example.toml` shows how.
In AUTO-MAS: log `logs/update.log`, success text `UPDATE_SUCCESS`, error text `UPDATE_FAILURE`. Put it first in the daily queue.

## Hooks

`hooks/` holds small PowerShell files for AUTO-MAS.

| File | Use |
| --- | --- |
| `Close-WutheringWaves.ps1`, `Close-AzurPromilia.ps1` | After-task hook of each user: nothing stays open, also when AUTO-MAS stopped a run at a time limit |
| `Heartbeat-Queue<N>-Start.ps1`, `-End.ps1` | Before and after a queue: ping [Healthchecks](https://healthchecks.io). Copy `heartbeat-urls.example.psd1` to `heartbeat-urls.psd1` and fill in the URLs |
| `Start-Snowbreak.ps1`, `Close-Snowbreak.ps1` | Start Snowbreak through Steam and wait for its window; close it afterwards. For a script AUTO-MAS runs itself |

## Licence

GPL-3.0. See `LICENSE`.
