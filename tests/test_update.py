import os
import unittest
from unittest.mock import call, patch

from runner import update


class UpdateTests(unittest.TestCase):
    @patch("runner.update.run")
    def test_sp_hold(self, run):
        self.assertEqual(update.PROJECTS["ok-sp"], ("sp", "oksp_path"))
        update.update_project("ok-sp", "sp", "hold", "git", "uv", False)
        run.assert_not_called()

    @patch("runner.update.run")
    @patch("runner.update.os.path.isfile", return_value=False)
    def test_sp_sync(self, exists, run):
        update.sync_dependencies("ok-sp", "uv", "sp", "git")
        python = os.path.join("sp", ".venv", "Scripts", "python.exe")
        self.assertEqual(run.call_args_list, [
            call(["uv", "venv", "--python", "3.12", ".venv"], "sp", 300),
            call(["uv", "pip", "sync", "--python", python, "--only-binary", ":all:",
                  "--require-hashes", "requirements.txt"], "sp", 1800),
            call([python, "-c", "import cv2, ok"], "sp", 300),
        ])

    @patch("runner.update.run", return_value="uv.lock")
    def test_locked_project(self, run):
        for name in ("ok-ww", "ok-ap"):
            update.sync_dependencies(name, "uv", name, "git")
            run.assert_any_call(["uv", "sync", "--frozen"], name, 1800)

    @patch("runner.update.os.path.isdir", return_value=True)
    @patch("runner.update.run")
    @patch("runner.update.sync_dependencies")
    def test_sp_rollback_uses_same_installer(self, sync, run, isdir):
        run.side_effect = ["abc refs/tags/v0.0.37", "false", "", "abc", "def", "main", "", "", ""]
        sync.side_effect = [update.UpdateError("sync failed"), None]
        with self.assertRaisesRegex(update.UpdateError, "still on main"):
            update.update_project("ok-sp", "sp", "", "git", "uv", False)
        run.assert_any_call(["git", "checkout", "--force", "main"], "sp", 300)
        self.assertEqual(sync.call_args_list, [call("ok-sp", "uv", "sp", "git")] * 2)
