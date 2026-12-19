# Wuthering Waves

Through [ok-ww](https://github.com/ok-oldking/ok-wuthering-waves).

```
python run.py ww run daily
python run.py ww run stamina
python run.py ww run weekly
python run.py ww check
python run.py ww close         close the game and ok-ww
```

AUTO-MAS says which account. For a run by hand, add `--account cn`.
Add `--dry-run` to see what a run would do, and `--force` to run although the Sheet or the stamina says skip.

Each call:

1. Reads your switches from the Sheet.
2. Reads stamina from the game launcher's API. For CN it can fall back to the Kuro BBS API.
3. Decides whether to run, and how much stamina to spend.
4. Writes your choices into ok-ww's config files. They are put back afterwards.
5. Starts the right game install, waits for the game window, then runs the ok-ww task.
6. Reads ok-ww's log to see whether the task finished, and what stamina the game showed.
7. Puts a row on top of the Sheet's results tab.
8. Ends its log with `WWRUN_SUCCESS` or `WWRUN_FAILURE <reason>`. AUTO-MAS reads that line.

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
