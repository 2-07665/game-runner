import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from runner.core.runlog import RunLog
from runner.games.sp import oksp, run as sp, settings as sp_settings
from runner.games.ww import run as ww, settings as ww_settings


class ReviewAlerts(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "main.py").touch()
        (root / "configs").mkdir()
        self.config = root / "settings.toml"
        self.config.write_text(f"""
[ww]
okww_path = '.'
review_webhook = 'https://example.invalid/ww'
[ww.accounts.cn]
server = 'cn'
[ap.kibo]
discord_webhook = 'https://example.invalid/kibo'
[sp]
review_webhook = 'https://example.invalid/private-token'
oksp_path = '.'
oksp_python = '{sys.executable}'
""", encoding="utf-8")
        self.post = self.enterContext(patch("runner.core.notify.urllib.request.urlopen"))
        self.log = RunLog(root / "run.log", "TEST", echo=False)

    def message(self, target):
        self.post.assert_called_once()
        request = self.post.call_args.args[0]
        self.assertEqual(request.full_url, f"https://example.invalid/{target}")
        data = json.loads(request.data)
        self.assertEqual(data["allowed_mentions"]["parse"], [])
        self.assertIn("需检查", data["content"])
        return data["content"]

    def test_ww_review_includes_account_even_if_sheet_fails(self):
        store = Mock()
        store.add_run.side_effect = OSError("offline")
        now = dt.datetime.now()
        report = ww.Report("daily", now, status="needs review", error="task warning")
        config = ww_settings.load(self.config)
        account = ww_settings.Account(name="cn", server="cn")
        self.assertEqual(ww._finish(config, account, store, report, self.log, now, False), 0)
        message = self.message("ww")
        self.assertIn("鸣潮 · cn · 日常", message)
        self.assertIn("task warning", message)

    def test_sp_review_webhook_failure_is_nonfatal(self):
        config = sp_settings.load(self.config)
        self.post.side_effect = OSError(config.discord_webhook)
        outcome = oksp.Outcome(finished=True, exit_code=0, needs_review=True, conclusion="足迹不足")
        with patch.object(sp.SheetStore, "open") as store, patch.object(oksp, "run_task", return_value=outcome):
            store.return_value.rows.return_value = []
            self.assertEqual(sp.run(config, self.log), 0)
        self.assertIn("足迹不足", self.message("private-token"))
        lines = self.log.path.read_text(encoding="utf-8")
        self.assertNotIn("private-token", lines)
        self.assertIn("TEST_SUCCESS", lines)

    def test_no_fallback_to_kibo(self):
        data = self.config.read_text(encoding="utf-8").replace("review_webhook =", "unused =")
        self.config.write_text(data, encoding="utf-8")
        self.assertEqual(ww_settings.load(self.config).discord_webhook, "")
        self.assertEqual(sp_settings.load(self.config).discord_webhook, "")

    def test_other_verdicts_and_preview_are_silent(self):
        now = dt.datetime.now()
        for status, preview in [("success", False), ("failure", False), ("skipped", False), ("needs review", True)]:
            ww._finish(Mock(), ww_settings.Account(name="cn", server="cn"), Mock(),
                       ww.Report("daily", now, status=status), RunLog(None, "TEST", echo=False), now, preview)
        self.post.assert_not_called()
