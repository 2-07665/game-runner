# Silver Palace

Copy the `[sp]` section from `settings.example.toml` to `settings.toml` and configure the shared `[sheet]`. Set up the game connection and 一键日常 in ok-sp first.

`python run.py update` follows the newest stable ok-sp tag and syncs its dedicated Python 3.12 `.venv` from the hashed Windows wheels in `requirements.txt`. Set `ok-sp = "hold"` under `[update]` to stay on a development branch. Use `--dry-run` to preview the selected tag.

## Sheet

In `SP_Config`, column A holds the labels and column B holds the checkboxes and dropdowns.

| Label | Default | Effect |
| --- | --- | --- |
| 日常任务 | TRUE | Uncheck to skip daily runs until enabled again. |
| 日常跳过一次 | FALSE | Check to skip the next run. The runner clears it after skipping. |
| 自动历练 | Local | Enable or disable training within 一键日常. |
| 历练类别 | Local | Choose 日常筹备, 潜质探索, 行装整顿 or 手法积累. |
| 选择副本 | Local | Pick a dungeon from the selected category. Select again after changing categories. |

`SP_Lists` filters the dungeon dropdown by category. If only one selection is filled or the pair is invalid, the runner skips training and logs a warning. Leave both blank to use the local target. A blank switch keeps the local switch. The runner temporarily overrides `configs/DailyUnifiedTask.json` and restores it after the run. Energy authorization, budgets and reward multipliers stay local. 重案回顾 requires manual team setup and is excluded.

Skips happen before process cleanup and count as success for AUTO-MAS. Use `--force` to bypass both switches without clearing a pending skip. A dry run reads the switches without writing. As with AP, unreadable settings fall back to running with local options.

`SP_Runs` gets the newest result directly below the header (时间, 任务, 结果, 用时(分), 说明). A Sheet write failure is logged and does not change the task verdict.

```
python run.py sp check
python run.py sp run daily --dry-run
python run.py sp run daily
```

Run AUTO-MAS as administrator so ok-sp can start unattended and cleanup can stop elevated processes. Use the log created by `check` at `logs/sp-daily.log`, keywords `SPRUN_SUCCESS` and `SPRUN_FAILURE`, and the after-task hook `hooks/Close-SilverPalace.ps1`. Set execution limits in AUTO-MAS.

Before every attempt, including retries, the runner closes any existing ok-sp, Silver Palace launcher and game processes so a stuck session cannot carry over. It then calls `main.py -t DailyUnifiedTask --headless` and lets ok-sp launch the game through the official launcher. The daily rejects `-e`.

## Footprint shortfall

If ok-sp reports a footprint shortfall as the only unfinished item and no items remain unstarted, a clean exit with 部分完成 or 结果待核验 counts as 需检查 (SPRUN_SUCCESS). AUTO-MAS skips the retry regardless of energy.

## Pending results

A clean exit with 完成 counts as success. For 结果待核验, the runner reads the current log's 结果统计. If 未开始 and 未完成 are both zero and the script exited cleanly, it records 需检查 in SP_Runs and emits SPRUN_SUCCESS to prevent retries. Missing counts, unfinished work and script errors keep pending records in place and report failure.

On 需检查 with 结果待核验, the runner moves active `daily-pending.json`, `daily-pending-*.json` and `estate-pending.txt` files from ok-sp's configs into a new folder under Automation's `state/sp-pending/`. This clears locks for all action types without verifying their effects. Another run can repeat an action even on the same day. Archive errors appear in the log and Sheet without triggering another game run.

After a normal exit or task failure, the runner stops ok-sp, the launcher and the game, even if already open before the run. The hook repeats this cleanup via `python run.py sp close` if AUTO-MAS interrupts the runner. Use a dedicated ok-sp Python environment. Generic `Launcher.exe` is matched only in known CN, Global and TapTap Silver Palace directories.
