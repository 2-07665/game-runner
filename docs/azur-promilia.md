# Azur Promilia

Through [ok-ap](https://github.com/longer-sausage/ok-ap).

```
python run.py ap run daily     ok-ap's 一键日常 (DailyTask)
python run.py ap run extra     the ok-ap task named by extra_task in settings.toml
python run.py ap run apap      a saved APAP-NEXT workflow, such as 巡游
python run.py ap check
python run.py ap close         close the game, ok-ap and APAP-NEXT
```

ok-ap starts and closes the game itself. game-runner closes a game left over from an earlier attempt first, and closes everything after a failure.
Add `--dry-run` to see what a run would do, and `--force` to run although the Sheet says skip.

For the AUTO-MAS script, see [AUTO-MAS](auto-mas.md). There are no accounts, so one AUTO-MAS user is enough.

The settings tab (`AP_Config`) uses the same label and value pairs:

| Label | Meaning |
| --- | --- |
| 日常任务, 锄大地任务, APAP工作流任务 | Run this task (`daily`, `extra`, `apap`). Empty means yes. |
| 日常跳过一次, 锄大地跳过一次, APAP工作流跳过一次 | Skip the next run. Cleared after use. |
| 委托类别 | Not read. It only narrows the 选择委托 dropdown in the Sheet. |
| 委托每日 | Enable or disable commissions during 一键日常 |
| 选择委托 | Commission to use when enabled |
| 新芽山谷地图等级 | 新芽山谷 difficulty, 1–7 (default 2) |
| 弗利斯城邦地图等级 | 弗利斯城邦 difficulty, 2–7 (default 2) |

Only the two commission options and two map levels above override local settings. Missing or blank values leave the local choice in place. Other options, including home tasks, incubation and boss kill limits, are managed in ok-ap.

When 委托每日 is set, the runner backs up both home files alongside DailyTask.json because ok-ap can migrate those three files together. It restores them after the run, including on failure. Open ok-ap directly after an upgrade to let it save the migration permanently.

The results tab (`AP_Runs`) gets one row per run: 时间, 任务, 结果, 用时(分), 说明.
A daily run fails when ok-ap reports parts as 未完成或失败, so AUTO-MAS tries again.

## Our own ok-ap plugins

`plugins/` holds ok-ap plugins that are maintained here, one folder each with a `manifest.json`. Before a run, game-runner copies a folder that differs into ok-ap's `ok_import` folder, which is where ok-ap loads plugins from. Edit them here, not there.

- `ok_ap_world_boss` (地图首领讨伐, class `WorldBossTask`): visits the map bosses. Set `extra_task = "WorldBossTask"`. A flying mount must be selected in the game. The 说明 column shows the number of kills and lists bosses it could not finish; the run still counts as done.

Use unlocked levels only. The plugin reads Chinese tier names for levels 1–7, with Roman numeral OCR as a fallback for levels 5–7. Switching and restoring were tested through level 5. Levels 6 and 7 were tested in the locked preview only. Before combat the plugin reads both regions separately and verifies each requested difficulty on the map. It stops if a required level is locked or the setting cannot be confirmed. It restores changed regions on completion and attempts the same cleanup on exceptions. A forced stop or lost game connection can prevent restoration. Check the original levels in the task log if interrupted.

For local rematches the plugin walks back during cooldown. It uses the previous kill's verified count and opens the map again after combat or if the boss fails to appear. The CSV under `user_data/reports/world_boss` records the distance before and after correction in metres. A confirmed shiny marker on the minimap or in the field during approach on foot or before attacking skips that boss for this run. The marker can belong to a nearby Kibo. The Sheet lists the boss and detection source, and the CSV records `special_skip`.

## APAP-NEXT workflows

`run.py ap run apap` lets ok-ap log in, then runs one saved workflow of [APAP-NEXT](https://github.com/xeKapw/AzurPromilia-AutoPilot) and closes everything. It needs an APAP-NEXT version with the `--run` option, and administrator rights, which AUTO-MAS has.

1. In APAP-NEXT, save a workflow with the steps to run. For a patrol, tick its routes first. The workflow may not contain a shutdown step or ask for confirmation before the patrol.
2. In APAP-NEXT under 设置 → 通知, add the Discord webhook and turn on the reports you want. APAP-NEXT sends finds and pictures itself.
3. Set `apap_path` and `apap_workflow` (the workflow's exact name) in `[ap]`.

A workflow in which some steps failed or were skipped counts as done; the 说明 column shows the counts. It fails when no step got anywhere. Do not end the workflow with an endless 刷闪 step: the run would go on until the AUTO-MAS time limit.
