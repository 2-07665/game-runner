import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from runner.core.progress import Progress, Sample
from runner.core.runlog import RunLog
from runner.core.sheet import SheetError
from runner.games.ap import apap, okap, run as run_mod, settings as settings_mod
from runner.games.ap.sheet import known_labels, parse_config

LINE = "2026-12-18 06:24:16,983 {level} TaskExecutor {text}"


def read(texts, level="INFO"):
    outcome = okap.Outcome()
    for text in texts:
        okap.read_line(LINE.format(level=level, text=text), outcome)
    return outcome


class SheetTests(unittest.TestCase):
    def test_boss_region_levels_are_independent(self):
        changes = parse_config([["新芽山谷地图等级", "1"], ["弗利斯城邦地图等级", "3"]], "extra").changes
        self.assertEqual(changes, {"WorldBossTask.json": {"新芽山谷地图等级": 1, "弗利斯城邦地图等级": 3}})

    def test_empty_tab_runs_everything_and_changes_nothing(self):
        config = parse_config([], "daily")
        self.assertEqual((config.enabled, config.skip_once, config.changes), (True, False, {}))

    def test_switches_and_only_the_options_that_have_a_value(self):
        rows = [["日常任务", "TRUE", "委托每日", "FALSE"], ["日常跳过一次", "是", "选择委托", "常青之庇"],
                ["锄大地任务", "否", "委托类别", "武备获取"], ["a note", "x"]]
        daily = parse_config(rows, "daily")
        self.assertTrue(daily.enabled and daily.skip_once)
        self.assertEqual(daily.changes, {"DailyTask.json": {"委托每日": False},
                                         "CommissionDailyTask.json": {"选择委托": "常青之庇"}})
        extra = parse_config(rows, "extra")
        self.assertEqual((extra.enabled, extra.skip_once, extra.changes), (False, False, {}))
        self.assertNotIn("a note", known_labels())

    def test_blank_and_retired_options_leave_local_settings_alone(self):
        rows = [["委托每日", "  ", "选择委托", ""], ["家园每日", "FALSE", "自动孵蛋", "TRUE"],
                ["新芽山谷地图等级", "", "弗利斯城邦地图等级", " "], ["每个首领最多击败次数", "1"]]
        for mode in ("daily", "extra"):
            self.assertEqual(parse_config(rows, mode).changes, {})

    def test_bad_value(self):
        with self.assertRaises(SheetError):
            parse_config([["委托每日", "maybe"]], "daily")


class LogTests(unittest.TestCase):
    def test_success(self):
        outcome = read(["DailyTask:日常完成!", "TaskExecutor:Successfully Executed Task, Exiting Game and App!"])
        self.assertEqual(run_mod.judge(outcome), ("success", ""))

    def test_incomplete_daily_fails_although_ok_ap_calls_it_done(self):
        outcome = read(["DailyTask:以下任务未完成或失败: ['家园每日']",
                        "TaskExecutor:Successfully Executed Task, Exiting Game and App!"])
        self.assertEqual(run_mod.judge(outcome), ("failure", "未完成或失败: ['家园每日']"))

    def test_exception(self):
        outcome = read(["DailyTask:任务失败标记 | 家园每日: 异常: 未能确认选中的奇波蛋可以孵化。"])
        relay = okap.read_line(LINE.format(level="ERROR", text="TaskExecutor:一键日常 exception stopped Traceback (most"), outcome)
        self.assertEqual(relay, "ok-ap ERROR TaskExecutor:一键日常 exception stopped")
        self.assertEqual(run_mod.judge(outcome)[0], "failure")
        self.assertIn("一键日常", outcome.error)
        self.assertEqual(outcome.notes, ["家园每日: 异常: 未能确认选中的奇波蛋可以孵化。"])

    def test_start_failure_and_silence(self):
        self.assertIn("start the game", read(["start_controller:waiting for game to start timed out: x"]).error)
        self.assertEqual(run_mod.judge(read(["DailyTask:开始任务: 家园每日"])), ("failure", "ok-ap 未报告任务完成"))
        self.assertIsNone(okap.read_line(LINE.format(level="DEBUG", text="x:Successfully Executed Task"), okap.Outcome()))

    def test_unfinished_bosses_are_a_note_not_a_failure(self):
        outcome = read(["WorldBossTask:以下首领未能完成: 菜鸡、大王", "TaskExecutor:Successfully Executed Task, Exiting Game and App!"])
        self.assertEqual(run_mod.judge(outcome), ("success", ""))
        self.assertEqual(outcome.notes, ["以下首领未能完成: 菜鸡、大王"])

    def test_special_boss_is_reported_once_without_failing_the_run(self):
        note = "发现特殊奇波，跳过首领 雷雷云（小地图）"
        outcome = read(["WorldBossTask:" + note] * 2 + ["TaskExecutor:Successfully Executed Task, Exiting Game and App!"])
        self.assertEqual(outcome.notes, [note])
        self.assertEqual(run_mod.judge(outcome), ("success", ""))

    def test_world_boss_kill_count_is_the_last_total(self):
        outcome = read(["WorldBossTask:info_set 已击败首领 1", "WorldBossTask:info_set 已击败首领 56",
                        "WorldBossTask:info_set 本日剩余挑战次数 0/5"])
        self.assertEqual(outcome.kills, 56)
        self.assertEqual(read(["DailyTask:日常完成!"]).kills, None)

    def test_command_names_the_task_by_class(self):
        self.assertEqual(okap.command(Path("py"), "DailyTask")[1:], ["main.py", "-t", "DailyTask", "-e"])


FAKE_OKAP = '''
import datetime, pathlib, sys, json
log = pathlib.Path("logs/ok-script.log")
def say(text, level="INFO"):
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S,%f")[:-3]
    with log.open("a", encoding="utf-8") as handle:
        handle.write(f"{stamp} {level} TaskExecutor {text}\\n")
say("ok:args " + " ".join(sys.argv[1:]))
say("DailyTask:家园每日=" + json.dumps(json.loads(pathlib.Path("configs/DailyTask.json").read_text(encoding="utf-8"))["家园每日"]))
MODE
'''


class CommissionOverlayTests(unittest.TestCase):
    def test_daily_restores_migration_as_a_unit(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            configs = root / "configs"
            configs.mkdir()
            (root / "main.py").touch()
            settings = settings_mod.parse({"ap": {"okap_path": folder, "okap_python": sys.executable}},
                                          root / "settings.toml")
            store = mock.Mock()
            store.rows.return_value = [["委托每日", "FALSE", "选择委托", "常青之庇"], ["委托类别", "武备获取"]]
            daily = configs / "DailyTask.json"
            commission = configs / "CommissionDailyTask.json"
            home = configs / "HomeDailyTask.json"
            incubate = configs / "HomeIncubateTask.json"
            daily.write_text('{"委托每日":true,"家园每日":false,"一键家园订单":true}', encoding="utf-8")
            commission.write_text('{"选择委托":"银光闪闪"}', encoding="utf-8")
            home.write_text('{"自动孵蛋":true}', encoding="utf-8")

            def snapshot():
                return {p.name: p.read_bytes() for p in configs.iterdir()}

            def task(*args, **kwargs):
                self.assertEqual(json.loads(daily.read_bytes()), {"委托每日": False, "家园每日": False, "一键家园订单": True})
                self.assertEqual(json.loads(commission.read_bytes()), {"选择委托": "常青之庇"})
                self.assertEqual(home.read_bytes(), original[home.name])
                self.assertFalse(incubate.exists())
                # Simulate the three writes made by migrate_home_daily on first launch.
                daily.write_text('{"委托每日":false,"家园每日":true,"孵化奇波":false}', encoding="utf-8")
                home.write_text('{"家园订单":true}', encoding="utf-8")
                incubate.write_text('{"自动孵蛋":true}', encoding="utf-8")
                if fail:
                    raise RuntimeError("fixture")
                return okap.Outcome(finished=True)

            original = snapshot()
            with mock.patch.object(run_mod, "_open", return_value=store), \
                    mock.patch.object(run_mod.plugins, "sync", return_value=[]), \
                    mock.patch.object(okap, "run_task", side_effect=task) as run_task:
                for fail in (False, True):
                    log = RunLog(root / "ap.log", "APRUN", echo=False)
                    if fail:
                        with self.assertRaisesRegex(RuntimeError, "fixture"):
                            run_mod.run(settings, "daily", log)
                    else:
                        self.assertEqual(run_mod.run(settings, "daily", log), 0)
                    self.assertEqual(snapshot(), original)
                self.assertEqual(run_task.call_count, 2)


class WholeRunTests(unittest.TestCase):
    """A stand-in ok-ap that only writes log lines. No Sheet: the run goes on with ok-ap's own settings."""

    def run_with(self, ending, mode="daily", extra=""):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fake = root / "ok-ap"
            (fake / "logs").mkdir(parents=True)
            (fake / "configs").mkdir()
            (fake / "configs" / "DailyTask.json").write_text('{"家园每日": true}', encoding="utf-8")
            (fake / "main.py").write_text(FAKE_OKAP.replace("MODE", ending), encoding="utf-8")
            settings = settings_mod.parse({"ap": {"okap_path": str(fake), "okap_python": sys.executable,
                                                  "extra_task": extra}}, root / "settings.toml")
            log = RunLog(root / "logs" / "ap.log", "APRUN", echo=False)
            quiet = lambda image: Progress(sample=lambda: Sample(False))  # no Windows tasklist in tests
            with mock.patch.object(okap, "Progress", quiet), mock.patch.object(okap, "close_all"), \
                    mock.patch.object(run_mod, "save_screenshot", return_value=False), \
                    mock.patch.object(run_mod, "_open", side_effect=SheetError("offline")):
                code = run_mod.run(settings, mode, log)
            lines = (root / "logs" / "ap.log").read_text(encoding="utf-8").splitlines()
            self.assertEqual(sum("APRUN_" in line for line in lines), 1)
            self.assertEqual((fake / "configs" / "DailyTask.json").read_text(encoding="utf-8"), '{"家园每日": true}')
            return code, lines

    def test_success(self):
        code, lines = self.run_with('say("TaskExecutor:Successfully Executed Task, Exiting Game and App!")')
        self.assertEqual(code, 0)
        self.assertIn("APRUN_SUCCESS success", lines[-1])
        self.assertTrue(any("ok:args -t DailyTask -e" in line for line in lines))

    def test_incomplete(self):
        code, lines = self.run_with(textwrap.dedent('''
            say("DailyTask:以下任务未完成或失败: ['每日收菜']")
            say("TaskExecutor:Successfully Executed Task, Exiting Game and App!")'''))
        self.assertEqual(code, 1)
        self.assertIn("APRUN_FAILURE failure; 未完成或失败: ['每日收菜']", lines[-1])

    def test_exit_without_finishing(self):
        code, lines = self.run_with("sys.exit(3)")
        self.assertEqual(code, 1)
        self.assertIn("exited with code 3", lines[-1])

    def test_extra_needs_a_task_name(self):
        code, lines = self.run_with("", mode="extra")
        self.assertIn("extra_task", lines[-1])
        code, lines = self.run_with('say("TaskExecutor:Successfully Executed Task")', mode="extra", extra="MyTask")
        self.assertEqual(code, 0)
        self.assertTrue(any("ok:args -t MyTask -e" in line for line in lines))


FAKE_APAP = """#!{python}
import json, pathlib, sys
assert sys.argv[1:4] == ["--run", "巡游", "--exit"]
pathlib.Path(sys.argv[5]).write_text(json.dumps({result}), encoding="utf-8")
"""


@unittest.skipIf(sys.platform == "win32", "the stand-in APAP-NEXT is a script")
class WorkflowRunTests(unittest.TestCase):
    def run_with(self, okap_lines, result):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "logs").mkdir()
            (root / "configs").mkdir()
            (root / "configs" / "DailyTask.json").write_text('{"家园每日": true}', encoding="utf-8")
            (root / "main.py").write_text(FAKE_OKAP.replace("MODE", okap_lines), encoding="utf-8")
            exe = root / apap.EXE
            exe.write_text(FAKE_APAP.format(python=sys.executable, result=repr(result)), encoding="utf-8")
            exe.chmod(0o755)
            settings = settings_mod.parse({"ap": {"okap_path": folder, "okap_python": sys.executable, "apap_path": folder,
                                                  "apap_workflow": "巡游"}}, root / "settings.toml")
            log = RunLog(root / "ap.log", "APRUN", echo=False)
            started, popen = [], subprocess.Popen

            def start(*args, **kwargs):
                started.append(popen(*args, **kwargs))
                return started[-1]

            quiet = lambda image: Progress(sample=lambda: Sample(False))
            with mock.patch.object(okap, "Progress", quiet), mock.patch.object(apap, "Progress", quiet), \
                    mock.patch.object(okap, "kill_python", lambda python: started and started[0].kill()), \
                    mock.patch.object(okap, "kill_images"), mock.patch.object(apap, "kill_images"), \
                    mock.patch.object(okap, "LOGIN_QUIET_SECONDS", 1), \
                    mock.patch.object(subprocess, "Popen", start), \
                    mock.patch.object(run_mod, "save_screenshot", return_value=False), \
                    mock.patch.object(run_mod, "_open", side_effect=SheetError("offline")):
                code = run_mod.run(settings, "apap", log)
            return code, len(started), (root / "ap.log").read_text(encoding="utf-8").splitlines()[-1]

    LOGGED_IN = '''
say("ClaimDailyTask:info_set current task in main esc=True")
say("ui_mixin:Page arrived: page_main")
import time; time.sleep(60)'''

    def test_login_then_workflow(self):
        code, started, last = self.run_with(self.LOGGED_IN, {"status": "done", "succeeded": 9})
        self.assertEqual((code, started), (0, 2))
        self.assertIn("完成 9，失败 0，跳过 0", last)

    def test_failed_login_starts_no_workflow(self):
        code, started, last = self.run_with('''
say("start_controller:waiting for game to start timed out")
import time; time.sleep(60)''', {"status": "done"})
        self.assertEqual((code, started), (1, 1))
        self.assertIn("登录失败", last)

    def test_verdicts(self):
        route = lambda status: {"status": status}
        self.assertTrue(apap.judge({"status": "partial", "steps": [route("task.failed"), route("task.partial")]})[0])
        self.assertFalse(apap.judge({"status": "partial", "steps": [route("task.failed")]})[0])
        self.assertEqual(apap.judge({"status": "notStarted", "error": "cli.notFound", "message": "没有找到工作流"}),
                         (False, "APAP-NEXT notStarted: 没有找到工作流"))


class SetupAndUpdateTests(unittest.TestCase):
    def test_workflow_needs_apap(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            settings = settings_mod.parse({"ap": {"okap_path": str(root), "okap_python": sys.executable}},
                                          root / "settings.toml")
            log = RunLog(root / "ap.log", "APRUN", echo=False)
            self.assertEqual(run_mod.run(settings, "apap", log), 1)
            self.assertIn("apap_path", (root / "ap.log").read_text(encoding="utf-8"))

    def test_newest_stable_release(self):
        from runner import update
        self.assertEqual(update.newest_stable(["v3.8.9", "v3.8.28", "v3.9.0-beta", "nightly"]), "v3.8.28")
        self.assertIsNone(update.newest_stable(["v1.0-rc1"]))


if __name__ == "__main__":
    unittest.main()
