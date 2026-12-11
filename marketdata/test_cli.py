"""The evening update leaves the Nubra account to the live run on a trading day."""

import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from market.calendar import IST
from marketdata import cli
from marketdata.cli import free_until
from marketdata.fetch import LoggedOut, Report, Stop


def at(day: int, hour: int, minute: int = 0) -> float:
    return datetime(2026, 12, day, hour, minute, tzinfo=IST).timestamp()


class Free(unittest.TestCase):
    def test_in_the_evening_the_account_is_free_until_the_next_weekdays_morning(self):
        self.assertEqual(free_until(at(23, 18)), at(24, 8, 30))
        self.assertEqual(free_until(at(24, 2)), at(24, 8, 30))
        self.assertEqual(free_until(at(25, 18)), at(28, 8, 30))  # Friday evening to Monday
        self.assertEqual(free_until(at(26, 11)), at(28, 8, 30))

    def test_in_the_hours_of_the_live_run_it_is_not_unless_it_is_a_holiday(self):
        for hour, minute in ((8, 30), (12, 0), (15, 59)):
            with self.assertRaisesRegex(Stop, "live run"):
                free_until(at(25, hour, minute))
            self.assertEqual(free_until(at(25, hour, minute), holiday=True), at(28, 8, 30))


class Backfill(unittest.TestCase):
    """The past can wait: Fyers isn't asked in the hours of the live run either, to leave the Mac to it."""

    def ends(self, now: datetime, holiday: bool = False) -> float:
        with (mock.patch.object(cli, "datetime", wraps=datetime) as clock, mock.patch.object(cli, "Downloader") as downloader,
              mock.patch.object(cli, "fyers"), mock.patch.object(cli, "update_exchange_files"), mock.patch.object(cli, "awake"),
              mock.patch.object(cli, "past_cash"), mock.patch("builtins.print")):
            clock.now.return_value = now
            downloader.return_value.run.return_value = Report()
            cli.backfill(prime=False, holiday=holiday)
            return downloader.call_args.kwargs["ends"]

    def test_it_stops_before_the_next_session(self):
        self.assertEqual(self.ends(datetime(2026, 12, 28, 17, tzinfo=IST)), datetime(2026, 12, 29, 8, 30, tzinfo=IST).timestamp())
        self.assertEqual(self.ends(datetime(2026, 12, 26, 11, tzinfo=IST)), datetime(2026, 12, 28, 8, 30, tzinfo=IST).timestamp())

    def test_it_does_not_start_in_one_unless_it_is_a_holiday(self):
        session = datetime(2026, 12, 28, 11, tzinfo=IST)
        with self.assertRaises(Stop):
            self.ends(session)
        self.assertEqual(self.ends(session, holiday=True), datetime(2026, 12, 29, 8, 30, tzinfo=IST).timestamp())


class Unattended(unittest.TestCase):
    def test_a_download_without_a_terminal_stops_when_fyers_wants_a_login(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder, "fyers")
            home.mkdir()
            (home / ".env").write_text("FYERS_APP_ID=app\nFYERS_SECRET=secret\n")
            for terminal, asks in ((True, input), (False, None)):
                with self.subTest(terminal=terminal), mock.patch.object(cli, "ROOT", Path(folder)), mock.patch("sys.stdin") as stdin:
                    stdin.isatty.return_value = terminal
                    self.assertIs(cli.fyers(prime=True).ask_user, asks)


class Stopping(unittest.TestCase):
    def test_a_login_that_ran_out_is_told_in_a_line(self):
        with mock.patch.object(cli, "app", side_effect=LoggedOut("no login since 06:30")), self.assertRaisesRegex(SystemExit, "06:30.*login"):
            cli.main()


class Awake(unittest.TestCase):
    def test_a_killed_download_does_not_keep_the_mac_awake(self):
        code = "import time; from marketdata.cli import awake\nwith awake(): print('in', flush=True); time.sleep(60)"
        child = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
        child.stdout.readline()
        (keeper,) = subprocess.run(["pgrep", "-P", str(child.pid), "caffeinate"], capture_output=True, text=True, check=True).stdout.split()
        child.kill()
        child.wait()
        child.stdout.close()
        for _ in range(50):
            if subprocess.run(["ps", "-p", keeper], capture_output=True, check=False).returncode:
                return
            time.sleep(0.1)
        os.kill(int(keeper), signal.SIGTERM)
        self.fail("caffeinate is still running")


if __name__ == "__main__":
    unittest.main()
