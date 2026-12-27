"""Run from ok-ap with uv run python -B ../Automation/tests/test_world_boss.py."""

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, call, patch

sys.path[:0] = [str(Path.cwd()), str(Path(__file__).resolve().parents[1])]
if not (Path.cwd() / "src/image/kibo_hunt.py").exists():
    raise unittest.SkipTest("Requires ok-ap and its game fixtures")

import cv2
from plugins.ok_ap_world_boss import world_boss_task as wb


class BossTests(unittest.TestCase):
    def setUp(self):
        self.task = Mock()
        self.task.tr.side_effect = lambda text: text
        self.task.active_time.return_value = 10
        self.task._report.row = {}
        self.target = next(b for b in wb.boss_targets() if b.marker.id == 1001014)
        lang = Path(wb.__file__).parent / "assets/lang/world_boss.json"
        data = json.loads(lang.read_text(encoding="utf-8"))
        from src.data.lang import LangModule
        self.task.lang.world_boss = LangModule({k: v["zh_CN"] for k, v in data.items()}, data)
        for name in ("_visit", "_check_special", "_difficulty_level", "_difficulty_actions"):
            setattr(self.task, name, getattr(wb.WorldBossTask, name).__get__(self.task))

    def test_high_level_previews_with_unreadable_numerals(self):
        for level, title in ((5, "灵之星流"), (6, "幽之星洋"), (7, "恒之星渊")):
            for footer in ("当前地图等级", "启用该难度"):
                action = SimpleNamespace(name=footer)
                self.task.ocr.side_effect = [[SimpleNamespace(name=title)], [action]]
                expected = action if footer == "启用该难度" else None
                self.assertEqual(wb.WorldBossTask._difficulty_menu(self.task, Mock()), (level, expected))

    def test_locked_preview_stops_before_input(self):
        t = self.task
        t._difficulty_menu = wb.WorldBossTask._difficulty_menu.__get__(t)
        t.is_loading_screen.return_value = False
        t._map_difficulty.return_value = None
        t.loop.return_value = [Mock(), Mock()]
        for level, title in ((6, "幽之星洋"), (7, "恒之星渊")):
            locked = SimpleNamespace(name="推进主线及提高星识等级，可解锁更高地图等级")
            t.ocr.side_effect = [[SimpleNamespace(name=title)], [locked]] * 2
            with self.assertRaisesRegex(wb.MapLockedError, f"{level} 尚未解锁"):
                wb.WorldBossTask._set_difficulty(t, wb.map_catalog()[100000], level)
        t.click.assert_not_called()
        t.send_key.assert_not_called()

    def test_unknown_preview_can_only_be_closed(self):
        task = object.__new__(wb.WorldBossTask)
        task.lang = self.task.lang
        footer = [SimpleNamespace(name="当前地图等级")]
        with patch.object(wb.BaseRouteTask, "map_panel_visible", return_value=False), \
                patch.object(wb.WorldBossTask, "ocr", side_effect=[[], [], footer, []]):
            self.assertIsNone(task._difficulty_menu(Mock()))
            self.assertTrue(task.map_panel_visible(Mock()))
            self.assertFalse(task.map_panel_visible(Mock()))

    def test_higher_difficulty_badges_and_ambiguous_ocr(self):
        t = self.task
        for labels, expected in [(["V"], 5), (["Ⅵ"], 6), (["VII"], 7), (["VIII"], None),
                                 (["VI", "I"], None), ([], None), (["Lv.70"], None)]:
            with self.subTest(labels=labels):
                t.ocr.side_effect = [[], [SimpleNamespace(name=s) for s in labels]]
                self.assertEqual(wb.WorldBossTask._difficulty_level(t, Mock(), (), ()), expected)

    def test_distinct_levels_restore_after_patrol_failure(self):
        t = self.task
        areas = wb.map_catalog()
        t.config_int.side_effect = [2, 7]
        t._open_difficulty.side_effect = [1, 6]
        with self.assertRaisesRegex(RuntimeError, "patrol"):
            with wb.WorldBossTask._boss_difficulties(t):
                self.assertEqual(t._set_difficulty.call_args_list, [call(areas[100000], 2), call(areas[101000], 7)])
                raise RuntimeError("patrol")
        self.assertEqual(t._restore_difficulty.call_args_list, [call(areas[101000], 6), call(areas[100000], 1)])

    def test_no_change_and_partial_setup(self):
        t = self.task
        t.config_int.return_value = 2
        t._open_difficulty.side_effect = [2, 2, 2, 3]
        with wb.WorldBossTask._boss_difficulties(t):
            pass
        t._set_difficulty.assert_not_called()
        t._restore_difficulty.assert_not_called()
        t._set_difficulty.side_effect = wb.MapUnavailableError("lost preview")
        with self.assertRaises(wb.MapUnavailableError):
            with wb.WorldBossTask._boss_difficulties(t):
                self.fail("unverified setup")
        t._restore_difficulty.assert_called_once_with(wb.map_catalog()[101000], 3)

    def test_invalid_second_level_rejected_before_input(self):
        self.task.config_int.side_effect = [2, 1]
        with self.assertRaises(ValueError):
            with wb.WorldBossTask._boss_difficulties(self.task):
                self.fail()
        self.task._open_difficulty.assert_not_called()

    def test_delayed_activation_needs_map_confirmation(self):
        t = self.task
        frame = SimpleNamespace(shape=(1080, 1920, 3))
        button = Mock()
        t.is_loading_screen.return_value = False
        t.loop.return_value = [frame] * 12
        t._map_difficulty.side_effect = [1] * 4 + [None] * 6 + [2, 2]
        t._difficulty_menu.side_effect = [(1, None)] * 2 + [(2, button)] * 2 + [None] * 2
        t.active_time.side_effect = range(0, 30, 2)
        wb.WorldBossTask._set_difficulty(t, Mock(), 2)
        self.assertEqual(t.click.call_args_list, [call(300, 172)] * 3 + [call(1862, 594), call(button)])
        self.assertEqual(t._map_difficulty.call_count, 12)

    def test_unknown_screen_times_out_without_clicking(self):
        t = self.task
        t.is_loading_screen.return_value = False
        t.loop.return_value = [None, SimpleNamespace(shape=(1080, 1920, 3))] * 3
        t._map_difficulty.return_value = t._difficulty_menu.return_value = None
        with self.assertRaises(wb.MapUnavailableError):
            wb.WorldBossTask._set_difficulty(t, Mock(), 2)
        t.click.assert_not_called()

    def test_correction_measures_final_distance_and_releases_keys(self):
        t = self.task
        t._resting_position.side_effect = [(14, 0), (0.5, 0)]
        with patch.object(wb, "RouteKeys") as keys:
            wb.WorldBossTask._walk(t, Mock(), (0, 0), correct=True)
            keys.return_value.__exit__.assert_called_once()
        self.assertEqual(t._report.row, {"offset_m": 14, "corrected_m": 0.5})
        self.assertFalse(t._approaching)

    def test_already_close_or_outside_range(self):
        t = self.task
        t._resting_position.side_effect = [(1, 0), (30, 0)]
        wb.WorldBossTask._walk(t, Mock(), (0, 0), correct=True)
        with self.assertRaises(wb.RouteNavigationError):
            wb.WorldBossTask._walk(t, Mock(), (0, 0), correct=True)
        t._follow_line.assert_not_called()

    def test_local_rematch_only_opens_map_for_verification(self):
        t = self.task
        t._near_respawn.return_value = True
        t._inspect_target.return_value = wb.Challenge(3, 55)
        self.assertEqual(t._visit(self.target, 20, wb.Challenge(4, 56)), (wb.Challenge(3, 55), True))
        t._inspect_target.assert_called_once_with(self.target)
        t._approach_target.assert_not_called()

    def test_missing_boss_rechecks_cooldown_before_travel(self):
        t = self.task
        t._near_respawn.return_value = False
        t._inspect_target.return_value = wb.Challenge(4, 8)
        self.assertEqual(t._visit(self.target, 20, wb.Challenge(4, 56)), (wb.Challenge(4, 8), False))
        t._approach_target.assert_not_called()
        t._fight.assert_not_called()

    def test_confirmed_shiny_skips_without_attacking_or_retrying(self):
        t = self.task
        t._fight = wb.WorldBossTask._fight.__get__(t)
        t._inspect_target.return_value = wb.Challenge(5)
        t.is_loading_screen.return_value = False
        frame = cv2.imread("tests/fixtures/kibo/shiny_flight.png")
        self.assertIsNotNone(frame)
        t.executor.method = SimpleNamespace()

        def frames(**kwargs):
            for stamp in (1, 1, 1.2):
                t.executor.method.frame_timestamp = stamp
                yield frame.copy()

        t.loop.side_effect = frames
        with tempfile.TemporaryDirectory() as tmp, patch.object(wb, "REPORTS_DIR", Path(tmp)), \
                patch.object(wb, "Combat") as combat, patch.object(wb, "read_boss_state", return_value=MagicMock()), \
                patch.object(wb, "on_foot_attack_visible", return_value=True):
            self.assertEqual(wb.WorldBossTask._circuit(t, [self.target], 5), 0)
            combat.return_value.combat_once.assert_not_called()
            with t._report.path.open(encoding="utf-8-sig") as f:
                row, = csv.DictReader(f)
            self.assertEqual((row["result"], row["special"]), ("special_skip", "小地图"))
            t.info_set.assert_any_call("特殊跳过首领", "雷雷云")


if __name__ == "__main__":
    unittest.main()
