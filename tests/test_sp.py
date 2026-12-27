import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

from runner.core import okscript
from runner.core.runlog import RunLog
from runner.core.sheet import SheetStore
from runner.games.sp import cli, oksp, settings, sheet
from runner.games.sp.run import run


def result(status):
    return ("2026-12-24 05:46:55,145 INFO TaskExecutor DailyUnifiedTask:info_set 任务结果 "
            f"一键日常 · {status} · 动作 23 / 已核验 4 · 返回主界面 是")


class SilverPalaceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.project = self.root / "ok-sp"
        (self.project / "logs").mkdir(parents=True)
        self.main = self.project / "main.py"
        self.main.touch()
        self.config = self.root / "settings.toml"
        self.config.write_text(f"[sp]\noksp_path='ok-sp'\noksp_python='{sys.executable}'\n", encoding="utf-8")
        self.settings = settings.load(self.config)
        self.log = RunLog(self.root / "logs/sp-daily.log", "SPRUN", echo=False)
        self.store = self.enterContext(patch.object(cli.SheetStore, "open")).return_value
        self.store.rows.return_value = [["日常任务", True], ["日常跳过一次", False]]

    def test_training_overlay_restored_on_failure(self):
        configs = self.project / "configs"
        configs.mkdir()
        path = configs / "DailyUnifiedTask.json"
        original = '{"自动历练": false, "允许消耗精力领奖": false, "日常筹备": "动机分析"}'
        path.write_text(original, encoding="utf-8")
        self.store.rows.return_value += [["自动历练", True], ["副本 1", "潜质探索", "重力实验"]]
        seen = []

        def fail(*args, **kwargs):
            seen.append(json.loads(path.read_text(encoding="utf-8")))
            raise RuntimeError("stopped")

        with patch.object(oksp, "close_all"), patch.object(oksp, "Progress"), patch.object(okscript, "follow", fail):
            self.assertEqual(run(self.settings, self.log), 1)
        self.assertEqual(seen, [dict(json.loads(original), 自动历练=True, 历练精力消耗="全部消耗",
                                     _历练全部消耗清单='[{"target":"重力实验"}]')])
        self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_all_energy_preserves_order_and_ignores_empty_slots(self):
        rows = [["自动历练", True], ["顺序", "历练类别", "选择副本"], ["副本 1", "潜质探索", "重力实验"],
                ["副本 2", "", ""], ["副本 3", "潜质探索", "燃烧实验"]]
        changes, warning = sheet.parse_config(rows).training_changes()
        self.assertFalse(warning)
        options = changes["DailyUnifiedTask.json"]
        self.assertEqual(options["历练精力消耗"], "全部消耗")
        self.assertEqual(json.loads(options["_历练全部消耗清单"]), [{"target": "重力实验"}, {"target": "燃烧实验"}])
        self.assertEqual(sheet.parse_config([["自动历练", True]]).training_changes(),
                         ({"DailyUnifiedTask.json": {"自动历练": True}}, ""))

    def test_training_ignores_invalid_rows_and_duplicates(self):
        rows = [["自动历练", True], ["副本 1", "日常筹备", "动机分析"]]
        for extra in ([["副本 2", "日常筹备", "动机分析"]], [["副本 2", "潜质探索"]],
                      [["副本 2", "", "重力实验"]], [["副本 2", "潜质探索", "动机分析"]],
                      [["副本 2", "潜质探索", "重力实验"], ["副本 3", "潜质探索", "燃烧实验"],
                       ["副本 4", "潜质探索", "凝结实验"]]):
            changes, warning = sheet.parse_config(rows + extra + [["副本 5", "日常筹备", "实战锻炼"]]).training_changes()
            self.assertFalse(warning)
            options = changes["DailyUnifiedTask.json"]
            self.assertTrue(options["自动历练"])
            expected = ["动机分析", "实战锻炼"] if len(extra) == 1 else ["动机分析", "重力实验", "燃烧实验"]
            self.assertEqual(json.loads(options["_历练全部消耗清单"]), [{"target": name} for name in expected])

    def test_duplicates_do_not_block_skip_once_reset(self):
        book = Mock()
        tab = book.worksheet.return_value
        tab.get_all_values.return_value = [["日常任务", True], ["日常跳过一次", True],
                                           ["副本 1", "日常筹备", "动机分析"], ["副本 2", "日常筹备", "动机分析"]]
        SheetStore(book).set_value("SP_Config", "日常跳过一次", "FALSE")
        tab.update.assert_called_once_with([["FALSE"]], "B2", value_input_option="USER_ENTERED")

    def test_training_switch_and_stale_dungeon(self):
        self.assertEqual(sheet.parse_config([]).training_changes(), ({}, ""))
        off = {"DailyUnifiedTask.json": {"自动历练": False}}
        rows = [["历练类别", "行装整顿"], ["选择副本", "重力实验"]]
        self.assertEqual(sheet.parse_config([["自动历练", False], *rows]).training_changes(), (off, ""))
        for selection in (rows, rows[:1], rows[1:], [], [["副本 1", "潜质探索"], ["副本 2", "日常筹备", "重力实验"]]):
            changes, warning = sheet.parse_config([["自动历练", True], *selection]).training_changes()
            self.assertEqual(changes, {"DailyUnifiedTask.json": {"自动历练": True}})
            self.assertFalse(warning)

    def test_disabled(self):
        self.store.rows.return_value = [["日常任务", False]]
        with patch.object(oksp, "run_task") as task:
            self.assertEqual(run(self.settings, self.log), 0)
            task.assert_not_called()
        self.store.set_value.assert_not_called()
        self.assertEqual(self.store.add_row.call_args.args[1][2], "跳过")

    def test_skip_once(self):
        self.store.rows.return_value = [["日常任务", "TRUE"], ["日常跳过一次", "TRUE"]]
        with patch.object(oksp, "run_task") as task:
            self.assertEqual(run(self.settings, self.log), 0)
            task.assert_not_called()
        self.store.set_value.assert_called_once_with("SP_Config", "日常跳过一次", "FALSE")
        self.store.add_row.assert_called_once_with("SP_Runs", [unittest.mock.ANY, "日常", "跳过",
                                                             unittest.mock.ANY, "日常跳过一次"], sheet.RUNS_HEADER)

    def test_preview_preserves_skip(self):
        self.store.rows.return_value = [["日常跳过一次", True]]
        with patch.object(oksp, "run_task") as task:
            self.assertEqual(run(self.settings, RunLog(None, "SPRUN", echo=False), dry_run=True), 0)
            task.assert_not_called()
        self.store.set_value.assert_not_called()
        self.store.add_row.assert_not_called()

    def test_force_preserves_skip(self):
        self.store.rows.return_value = [["日常任务", False], ["日常跳过一次", True]]
        with patch.object(oksp, "run_task", return_value=oksp.Outcome(finished=True, exit_code=0)):
            self.assertEqual(run(self.settings, self.log, force=True), 0)
        self.store.set_value.assert_not_called()
        self.assertEqual(self.store.add_row.call_args.args[1][2], "成功")

    def test_dry_run(self):
        with patch.object(oksp, "run_task") as task, patch.object(oksp, "close_all") as close:
            self.assertEqual(cli.main(["--settings", str(self.config), "run", "daily", "--dry-run"]), 0)
            task.assert_not_called()
            close.assert_not_called()
        self.assertFalse(self.log.path.exists())

    def test_headless_daily(self):
        self.main.write_text(
            "import sys\nfrom pathlib import Path\n"
            "assert sys.argv[1:] == ['-t', 'DailyUnifiedTask', '--headless']\n"
            f"Path('logs/ok-script.log').write_text({result('完成')!r} + '\\n', encoding='utf-8')\n",
            encoding="utf-8")
        with patch.object(oksp, "close_all") as close, patch.object(oksp, "Progress") as progress:
            progress.return_value.poll.return_value = None
            self.assertEqual(run(self.settings, self.log), 0)
            self.assertEqual(close.call_args_list, [call(self.settings.oksp_python)] * 2)
        self.assertIn("SPRUN_SUCCESS", self.log.path.read_text(encoding="utf-8"))

    def test_only_final_summary_counts(self):
        outcome = oksp.Outcome()
        oksp.read_line(result("完成").split("任务结果")[0] + "任务结果 城市地产 · 一键日常 · 游戏窗口", outcome)
        self.assertFalse(outcome.finished)
        for status in ("部分完成", "结果待核验", "总超时", "无启用项目"):
            outcome = oksp.Outcome()
            oksp.read_line(result(status), outcome)
            self.assertIn(status, outcome.error)

    def test_footprint_shortfall(self):
        prefix = result("完成").split("任务结果")[0]
        for status, counts, review in [
            ("结果待核验", "未开始 0 · 未完成 1", True),
            ("部分完成", "未开始 0 · 未完成 1", True),
            ("结果待核验", "未开始 1 · 未完成 1", False),
            ("部分完成", "未开始 0 · 未完成 2", False),
            ("有模块失败", "未开始 0 · 未完成 1", False),
        ]:
            with self.subTest(status=status, counts=counts):
                outcome = oksp.Outcome(exit_code=0)
                oksp.read_line(prefix + "结果统计 " + counts, outcome)
                oksp.read_line(prefix + "结果 · 城中漫游/足迹 未完成（部分完成）：还差 50 足迹", outcome)
                oksp.read_line(result(status), outcome)
                with patch.object(oksp, "run_task", return_value=outcome), patch(
                        "runner.games.sp.run.archive_pending", return_value="archived") as archive:
                    code = run(self.settings, RunLog(None, "SPRUN", echo=False))
                self.assertEqual(code, 0 if review else 1)
                self.assertEqual(archive.called, review and status == "结果待核验")
                row = self.store.add_row.call_args.args[1]
                self.assertEqual(row[2], "需检查" if review else "失败")
                if review:
                    self.assertIn("足迹不足", row[4])

    def test_other_partial_result_still_fails(self):
        outcome = oksp.Outcome(counts="未开始 0 · 未完成 1")
        oksp.read_line(result("完成").split("任务结果")[0] + "结果 · 城中漫游/足迹 未完成（部分完成）：页面识别失败", outcome)
        oksp.read_line(result("部分完成"), outcome)
        self.assertTrue(outcome.error)

    def pending_run(self, counts, exit_code=0, error=""):
        outcome = oksp.Outcome(exit_code=exit_code, error=error)
        prefix = result("完成").split("任务结果")[0]
        oksp.read_line(prefix + "结论 一键日常 · 已锁定城市地产｜建议：核对", outcome)
        oksp.read_line(prefix + "结果统计 " + counts, outcome)
        oksp.read_line(result("结果待核验"), outcome)
        with patch.object(oksp, "run_task", return_value=outcome):
            return run(self.settings, self.log)

    def test_pending_retry_then_archive(self):
        configs = self.project / "configs"
        configs.mkdir()
        records = ["daily-pending-estate.json", "daily-pending.json", "estate-pending.txt"]
        for name in records + ["DailyUnifiedTask.json"]:
            (configs / name).write_text(name)
        self.assertEqual(self.pending_run("已完成 0 · 已跳过 0 · 未开始 3 · 待核验 1 · 未完成 0"), 1)
        self.assertTrue(all((configs / name).exists() for name in records))
        self.assertEqual(self.store.add_row.call_args.args[1][2], "失败")
        self.log = RunLog(self.log.path, "SPRUN", echo=False)
        self.assertEqual(self.pending_run("已完成 1 · 已跳过 3 · 未开始 0 · 待核验 0 · 未完成 0"), 0)
        row = self.store.add_row.call_args.args[1]
        self.assertEqual(row[2], "需检查")
        self.assertIn("城市地产", row[4])
        self.assertIn("SPRUN_SUCCESS 需检查", self.log.path.read_text(encoding="utf-8"))
        archive, = (self.root / "state/sp-pending").iterdir()
        for name in records:
            self.assertFalse((configs / name).exists())
            self.assertEqual((archive / name).read_text(), name)
        self.assertTrue((configs / "DailyUnifiedTask.json").exists())

    def test_pending_failure_never_archives(self):
        with patch("runner.games.sp.run.archive_pending") as archive:
            for counts, code, error in [("未开始 0 · 未完成 1", 0, ""), ("", 0, ""),
                                        ("未开始 0 · 未完成 0", 1, ""),
                                        ("未开始 0 · 未完成 0", 0, "exception")]:
                self.log = RunLog(None, "SPRUN", echo=False)
                self.assertEqual(self.pending_run(counts, code, error), 1)
            archive.assert_not_called()

    def test_archive_failure_does_not_replay_finished_work(self):
        with patch("runner.games.sp.run.archive_pending", side_effect=PermissionError("locked")):
            self.assertEqual(self.pending_run("已完成 2 · 已跳过 0 · 未开始 0 · 待核验 1 · 未完成 0"), 0)
        self.assertIn("归档失败", self.store.add_row.call_args.args[1][4])

    def test_launch_error_cleanup(self):
        with patch.object(okscript, "follow", side_effect=OSError("launch failed")), patch.object(oksp, "close_all") as close:
            with self.assertRaises(OSError):
                oksp.run_task(self.settings, self.log.line, lambda: None)
            self.assertEqual(close.call_args_list, [call(self.settings.oksp_python)] * 2)

    def test_long_running_task_waits_for_completion(self):
        with (patch.object(okscript.subprocess, "Popen") as process,
              patch.object(okscript.time, "monotonic", side_effect=[0, 7200, 7201]),
              patch.object(okscript.time, "sleep"),
              patch.object(okscript, "LogFollower") as follower,
              patch.object(oksp, "Progress") as progress,
              patch.object(okscript, "run_quiet") as kill,
              patch.object(oksp, "close_all")):
            process.return_value.poll.side_effect = [None, None, 0, 0, 0]
            follower.return_value.new_lines.side_effect = [[], [], [result("完成")], []]
            progress.return_value.poll.return_value = None
            self.assertEqual(run(self.settings, self.log), 0)
            progress.return_value.poll.assert_called_with(7200)
            kill.assert_not_called()

    def test_task_error_screenshots_before_cleanup(self):
        events = []
        with (patch.object(okscript.subprocess, "Popen") as process,
              patch.object(okscript.time, "monotonic", side_effect=[0, okscript.ERROR_GRACE_SECONDS]),
              patch.object(okscript.time, "sleep"),
              patch.object(okscript, "LogFollower") as follower,
              patch.object(oksp, "Progress") as progress,
              patch.object(okscript, "run_quiet"),
              patch("runner.games.sp.run.save_screenshot", side_effect=lambda path: events.append("shot")),
              patch.object(oksp, "close_all", side_effect=lambda python: events.append("close"))):
            process.side_effect = lambda *args, **kwargs: events.append("launch") or process.return_value
            process.return_value.poll.return_value = None
            progress.return_value.poll.return_value = None
            follower.return_value.new_lines.side_effect = [[result("部分完成")], [], []]
            self.assertEqual(run(self.settings, self.log), 1)
        self.assertEqual(events, ["close", "launch", "shot", "close"])
        self.assertEqual(self.store.add_row.call_args.args[1][2], "失败")
        self.assertIn("SPRUN_FAILURE 一键日常 · 部分完成", self.log.path.read_text(encoding="utf-8"))

    def test_close_hook_scopes_generic_launcher(self):
        with (patch.object(oksp, "kill_python") as python, patch.object(oksp, "kill_images") as images,
              patch.object(oksp, "run_quiet") as quiet):
            self.assertEqual(cli.main(["--settings", str(self.config), "close"]), 0)
            python.assert_called_once_with(sys.executable)
            images.assert_called_once_with(("SilverPalaceLauncherCN.exe", "SilverPalaceLauncherGlobal.exe",
                                            "SilverPalaceClient-Win64-Shipping.exe"))
            self.assertIn(oksp.LAUNCHER_PATH, quiet.call_args.args[0][-1])
        pattern = re.compile(oksp.LAUNCHER_PATH, re.I)
        for folder in ("SilverPalaceLauncherCN", "SilverPalaceLauncherGlobal", r"PC Games\754910\TapTap"):
            self.assertRegex(fr"C:\Games\{folder}\Launcher.exe", pattern)
        self.assertNotRegex(r"C:\Games\Other\Launcher.exe", pattern)
