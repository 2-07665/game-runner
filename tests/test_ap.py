import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from runner.core.progress import Progress, Sample
from runner.core.runlog import RunLog
from runner.core.sheet import SheetError
from runner.games.ap import okap, run as run_mod, settings as settings_mod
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
        rows = [["日常任务", "TRUE", "家园每日", "FALSE"], ["日常跳过一次", "是", "选择委托", "常青之庇"],
                ["锄大地任务", "否", "自动孵蛋", ""], ["a note", "x"]]
        daily = parse_config(rows, "daily")
        self.assertTrue(daily.enabled and daily.skip_once)
        self.assertEqual(daily.changes, {"DailyTask.json": {"家园每日": False},
                                         "CommissionDailyTask.json": {"选择委托": "常青之庇"}})
        extra = parse_config(rows, "extra")
        self.assertEqual((extra.enabled, extra.skip_once, extra.changes), (False, False, {}))
        self.assertNotIn("a note", known_labels())

    def test_bad_value(self):
        with self.assertRaises(SheetError):
            parse_config([["每日收菜", "maybe"]], "daily")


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
        self.assertEqual(parse_config([["每个首领最多击败次数", "1"]], "extra").changes,
                         {"WorldBossTask.json": {"每个首领最多击败次数": 1}})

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
            with mock.patch.object(okap, "Progress", quiet):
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


class KiboAndUpdateTests(unittest.TestCase):
    def test_kibo_needs_autopilot(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            settings = settings_mod.parse({"ap": {"okap_path": str(root), "okap_python": sys.executable}},
                                          root / "settings.toml")
            log = RunLog(root / "ap.log", "APRUN", echo=False)
            self.assertEqual(run_mod.run(settings, "kibo", log), 1)
            self.assertIn("apap_path", (root / "ap.log").read_text(encoding="utf-8"))

    def test_kibo_settings_and_log_sink(self):
        from runner.games.ap import kibo
        lines = []
        kibo.configure("C:/ok-ap", "py", "C:/apap", "C:/data", {"discord_webhook": ""}, lines.append)
        kibo.notify("hello")
        self.assertEqual(lines, ["no discord_webhook in settings.toml [ap.kibo]; message not sent"])
        self.assertTrue(kibo.APAP_EXE.endswith("APAP-实机.exe"))

    def test_newest_stable_release(self):
        from runner import update
        self.assertEqual(update.newest_stable(["v3.8.9", "v3.8.28", "v3.9.0-beta", "nightly"]), "v3.8.28")
        self.assertIsNone(update.newest_stable(["v1.0-rc1"]))


if __name__ == "__main__":
    unittest.main()
