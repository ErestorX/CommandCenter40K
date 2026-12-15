"""The key to UWUr's encrypted database: kept by the app, handed to UWUr, checked when pasted; and the key window.
The checks that open the database need the real key ($UWUR_KEY, $UWUR_KEY_FILE or ~/uwur.key)."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")       # before Qt starts: no screen is needed, none is used

from uwur.sealed import read_key

from command_center import uwur_key

KEY = read_key(required=False)


class KeyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.file = self.tmp / "user_data" / "uwur.key"
        env = {k: v for k, v in os.environ.items() if k not in ("UWUR_KEY", "UWUR_KEY_FILE")}
        env["UWUR_CACHE"] = str(self.tmp / "cache")            # nothing opened before: every key is really tried
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_saved_key_goes_to_uwur_unless_it_has_one(self):
        uwur_key.use_saved_key(self.file)
        self.assertNotIn("UWUR_KEY_FILE", os.environ)              # none saved
        self.file.parent.mkdir(parents=True)
        self.file.write_text("a key\n", encoding="utf-8")
        uwur_key.use_saved_key(self.file)
        self.assertEqual(os.environ["UWUR_KEY_FILE"], str(self.file))
        os.environ["UWUR_KEY_FILE"] = "elsewhere"
        uwur_key.use_saved_key(self.file)
        self.assertEqual(os.environ["UWUR_KEY_FILE"], "elsewhere")  # one given otherwise comes first

    def test_the_database_is_encrypted(self):
        self.assertIsNotNone(uwur_key.bundle())
        if Path.home().joinpath("uwur.key").is_file():
            self.skipTest("~/uwur.key: UWUr has a key of its own here")
        self.assertIn("key", uwur_key.database_problem())          # none given: it says what it needs

    def test_a_wrong_key_is_refused_and_not_kept(self):
        self.assertIn("Paste", uwur_key.try_key("  ", self.file))
        self.assertIn("doesn't open", uwur_key.try_key("not the key", self.file))
        self.assertFalse(self.file.exists())

    @unittest.skipUnless(KEY, "no UWUr key here ($UWUR_KEY, $UWUR_KEY_FILE or ~/uwur.key)")
    def test_the_right_key_opens_the_database_and_is_kept(self):
        self.assertIsNone(uwur_key.try_key(f"  {KEY}\n", self.file))
        self.assertEqual(self.file.read_text(encoding="utf-8"), KEY + "\n")
        self.assertEqual(os.environ["UWUR_KEY_FILE"], str(self.file))
        self.assertIsNone(uwur_key.database_problem())
        from uwur.api import Engine
        self.assertTrue(Engine().factions())


class KeyDialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from command_center.ui.app import application
        cls.qt = application()

    def test_a_key_is_checked_then_kept(self):
        from PySide6.QtWidgets import QDialog

        from command_center.ui.keydialog import KeyDialog
        from tests.test_ui_auspex import wait_until
        tried = []

        def try_key(key):
            tried.append(key)
            return None if key == "good" else "This key doesn't open UWUr's database."
        with mock.patch.object(uwur_key, "try_key", try_key):
            d = KeyDialog("No key for the encrypted database")
            self.assertIn("No key", d.details.text())
            d.check()
            self.assertIn("Paste", d.problem.text())               # nothing typed: nothing tried
            self.assertEqual(tried, [])
            d.key.setText("bad")
            d.check()
            self.assertTrue(wait_until(lambda: d.task is None))
            self.assertIn("doesn't open", d.problem.text())
            self.assertEqual(d.result(), 0)
            d.key.setText("good")
            d.check()
            self.assertTrue(wait_until(lambda: d.task is None))
            self.assertEqual(d.result(), QDialog.Accepted)
            self.assertEqual(tried, ["bad", "good"])


if __name__ == "__main__":
    unittest.main()
