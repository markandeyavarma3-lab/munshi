import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from munshi import __main__ as cli
from munshi.reminders import ReminderLog
from munshi.settings import defaults

root = Path(__file__).resolve().parent.parent


class PrivacyTests(unittest.TestCase):
    def testReminderLogIsOwnerOnly(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "data" / "reminders.db"
            ReminderLog(path).record("Real Customer", 100)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(os.stat(path.parent).st_mode), 0o700)

    def testRealDataNotOpenToNetworkWithoutPin(self):
        config = dict(defaults, webHost="0.0.0.0", pin="")
        with mock.patch.object(cli, "serve") as serve, mock.patch.object(cli, "ReminderLog") as log:
            self.assertEqual(cli.commandWeb(config, demo=False, openBrowser=False), 1)
            serve.assert_not_called()
            log.assert_not_called()  # refused before any file is created

    def testGitIgnoresPrivateFiles(self):
        if not (root / ".git").exists():
            self.skipTest("not a git checkout")
        private = ["settings.json", "settings.office.json", "data/reminders.db", "dues.csv", "export.xlsx",
                   "daybook.xml", "gstr1.pdf", "exports/anything.txt", "munshi.log"]
        result = subprocess.run(["git", "-C", str(root), "check-ignore", "--no-index", *private],
                                capture_output=True, text=True)
        self.assertEqual(sorted(result.stdout.split()), sorted(private))
        public = subprocess.run(["git", "-C", str(root), "check-ignore", "--no-index", "settings.example.json"],
                                capture_output=True, text=True)
        self.assertEqual(public.stdout.strip(), "")  # the example must stay in git


if __name__ == "__main__":
    unittest.main()
