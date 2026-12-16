"""End-to-end tests for the SpamCheck command-line interface."""

from __future__ import annotations

import csv
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from spamcheck.cli import main
from spamcheck.paths import spam_csv_path
from spamcheck.spam_store import append_event


class CliTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name)
        self._old_home = os.environ.get("SPAMCHECK_HOME")
        os.environ["SPAMCHECK_HOME"] = str(self.home)
        self.addCleanup(self._restore_home)

    def _restore_home(self):
        if self._old_home is None:
            os.environ.pop("SPAMCHECK_HOME", None)
        else:
            os.environ["SPAMCHECK_HOME"] = self._old_home

    def _run(self, argv, stdin_text=""):
        out = io.StringIO()
        err = io.StringIO()
        old_stdin = sys.stdin
        sys.stdin = io.StringIO(stdin_text)
        try:
            with redirect_stdout(out), redirect_stderr(err):
                try:
                    code = main(argv)
                except SystemExit as exc:
                    code = exc.code if isinstance(exc.code, int) else 1
        finally:
            sys.stdin = old_stdin
        return code, out.getvalue(), err.getvalue()

    def _write_ftc_file(self, name="ftc.csv"):
        path = self.home / name
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(
                ["Phone Number", "Subject", "Recorded_Message_Or_Robocall"]
            )
            writer.writerow(["2025550123", "Car warranty", "Y"])
            writer.writerow(["2025550123", "IRS or tax", "N"])
        return path


class HelpAndListTests(CliTestCase):
    def test_help_lists_every_flag_and_fits_screen(self):
        code, out, err = self._run(["-h"])
        self.assertEqual(code, 0)
        for flag in [
            "-l",
            "--list",
            "--search",
            "--info",
            "--import-ftc",
            "--export",
            "--import",
        ]:
            self.assertIn(flag, out)
        self.assertIn("reportfraud.ftc.gov", out)
        self.assertIn("7726", out)
        for line in (out + "\n" + err).splitlines():
            self.assertLess(len(line), 60, line)

    def test_empty_saved_list(self):
        code, out, _ = self._run(["-l"])
        self.assertEqual(code, 0)
        self.assertIn("Your spam list is empty.", out)

    def test_no_input(self):
        code, out, err = self._run([], stdin_text="")
        self.assertEqual(code, 0)
        self.assertIn("No input received.", err)


class SearchAndSaveTests(CliTestCase):
    def test_status_flow_from_no_reports_to_reported(self):
        code, out, _ = self._run(["--search", "+1 202 555 0123"])
        self.assertEqual(code, 0)
        self.assertIn("Status: NO REPORTS", out)
        self.assertIn("Your list: not saved", out)
        self.assertIn("https://reportfraud.ftc.gov", out)
        self.assertIn("7726", out)

        ftc_file = self._write_ftc_file()
        code, out, _ = self._run(["--import-ftc", str(ftc_file)])
        self.assertEqual(code, 0)
        self.assertIn("FTC IMPORT", out)
        self.assertIn("Rows read: 2", out)
        self.assertIn("Valid complaints: 2", out)
        self.assertIn("Top subject: Car warranty", out)
        self.assertIn("FTC totals: 2 complaints / 1 numbers", out)
        self.assertIn("unverified consumer reports", out)

        code, out, _ = self._run(["--search", "+1 202 555 0123"])
        self.assertEqual(code, 0)
        self.assertIn("Status: REPORTED", out)
        self.assertIn("Your list: not saved", out)
        self.assertIn("FTC complaints: 2", out)
        self.assertIn("Robocall reports: 1", out)
        self.assertIn("Top subject: Car warranty", out)

        code, out, _ = self._run(
            ["+1 202 555 0123"],
            stdin_text="y\n1\nWarranty call\n",
        )
        self.assertEqual(code, 0)
        self.assertIn("Saved to your spam list.", out)
        self.assertIn("Tag: car warranty", out)
        self.assertIn("Note: Warranty call", out)
        with spam_csv_path().open("r", encoding="utf-8", newline="") as handle:
            self.assertEqual(len(list(csv.DictReader(handle))), 1)

        code, out, _ = self._run(["--search", "+1 202 555 0123"])
        self.assertEqual(code, 0)
        self.assertIn("Status: REPORTED", out)
        self.assertIn("Your list: 1 save", out)
        self.assertIn("FTC complaints: 2", out)

        code, out, _ = self._run(
            ["+1 202 555 0123"],
            stdin_text="y\n3\nSecond call\n",
        )
        self.assertEqual(code, 0)
        self.assertIn("Saved again. Call count: 2.", out)
        self.assertIn("Tag: fake bank", out)

        code, out, _ = self._run(["-l"])
        self.assertEqual(code, 0)
        self.assertIn("1 number / 2 saves", out)
        self.assertIn("2 saves", out)
        self.assertIn("car warranty (1), fake bank (1)", out)
        self.assertIn("Note: Second call", out)

    def test_status_reported_only_with_ftc_complaints(self):
        append_event("+1 202 555 0123", tag="other")
        ftc_file = self._write_ftc_file()
        self._run(["--import-ftc", str(ftc_file)])

        code, out, _ = self._run(["--search", "+1 202 555 0123"])
        self.assertEqual(code, 0)
        self.assertIn("Status: REPORTED", out)
        self.assertIn("FTC complaints: 2", out)

    def test_status_seen_before_when_only_on_own_list(self):
        append_event("+1 202 555 0123", tag="other")

        code, out, _ = self._run(["--search", "+1 202 555 0123"])
        self.assertEqual(code, 0)
        self.assertIn("Status: SEEN BEFORE", out)
        self.assertNotIn("Status: REPORTED", out)
        self.assertIn("Your list: 1 save", out)
        self.assertIn("FTC complaints: 0 (no imported report)", out)

    def test_status_no_reports_when_on_neither(self):
        code, out, _ = self._run(["--search", "+1 202 555 0123"])
        self.assertEqual(code, 0)
        self.assertIn("Status: NO REPORTS", out)
        self.assertIn("Your list: not saved", out)
        self.assertIn("FTC complaints: 0 (no imported report)", out)
        self.assertIn("Area: Washington", out)

    def test_info_shows_metadata_and_does_not_save(self):
        code, out, _ = self._run(["--info", "+1 202 555 0123"])
        self.assertEqual(code, 0)
        self.assertIn("NUMBER INFO", out)
        self.assertIn("National: (202) 555-0123", out)
        self.assertIn("E.164: +12025550123", out)
        self.assertIn("Area: Washington", out)
        self.assertIn("Type: Fixed line or mobile", out)
        self.assertIn("VoIP: no", out)
        self.assertIn("Timezones: America/New_York", out)
        self.assertIn("Your list: not saved", out)
        self.assertIn(
            "cannot track a phone", " ".join(out.split())
        )
        self.assertFalse(spam_csv_path().exists())

    def test_info_reports_voip_numbers(self):
        code, out, _ = self._run(["--info", "+44 560 000 0000"])
        self.assertEqual(code, 0)
        self.assertIn("Type: VoIP", out)
        self.assertIn("VoIP: yes", out)

    def test_info_rejects_invalid_number(self):
        code, _, err = self._run(["--info", "12345"])
        self.assertEqual(code, 1)
        self.assertIn("Error:", err)

    def test_interactive_retries_invalid_number(self):
        code, out, err = self._run(
            [],
            stdin_text="12345\n+1 202 555 0123\nn\n",
        )
        self.assertEqual(code, 0)
        self.assertIn("Error:", err)
        self.assertIn("PHONE CHECK", out)
        self.assertIn("Not saved.", out)
        self.assertIn("https://consumercomplaints.fcc.gov", out)
        self.assertFalse(spam_csv_path().exists())

    def test_invalid_search_number(self):
        code, _, err = self._run(["--search", "12345"])
        self.assertEqual(code, 1)
        self.assertIn("Error:", err)

    def test_number_cannot_be_combined_with_action(self):
        code, _, err = self._run(["-l", "+1 202 555 0123"])
        self.assertEqual(code, 2)
        self.assertIn("cannot be combined", err)

    def test_missing_ftc_file(self):
        code, _, err = self._run(["--import-ftc", str(self.home / "nope.csv")])
        self.assertEqual(code, 1)
        self.assertIn("Error:", err)


class ShareTests(CliTestCase):
    def test_export_then_import_shared_list(self):
        append_event(
            "+1 202 555 0123",
            tag="car warranty",
            note="shared",
            timestamp="2026-04-01T10:00:00+00:00",
        )
        export_path = self.home / "shared-list.csv"

        code, out, _ = self._run(["--export", str(export_path)])
        self.assertEqual(code, 0)
        self.assertIn("EXPORT", out)
        self.assertIn("Events: 1", out)
        self.assertIn("Numbers: 1", out)
        self.assertTrue(export_path.exists())

        second_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(second_tmp.cleanup)
        second_home = Path(second_tmp.name)
        os.environ["SPAMCHECK_HOME"] = str(second_home)

        code, out, _ = self._run(["--import", str(export_path)])
        self.assertEqual(code, 0)
        self.assertIn("IMPORT", out)
        self.assertIn("New events: 1", out)
        self.assertIn("Numbers in import: 1", out)
        self.assertTrue((second_home / "my-spam-list.csv").exists())

        code, out, _ = self._run(["-l"])
        self.assertEqual(code, 0)
        self.assertIn("+1 202-555-0123", out)
        self.assertIn("car warranty (1)", out)

        code, out, _ = self._run(["--import", str(export_path)])
        self.assertEqual(code, 0)
        self.assertIn("New events: 0", out)
        self.assertIn("Duplicates skipped: 1", out)

    def test_bad_shared_list(self):
        bad = self.home / "bad.csv"
        bad.write_text("name\nAlice\n", encoding="utf-8")
        code, _, err = self._run(["--import", str(bad)])
        self.assertEqual(code, 1)
        self.assertIn("Error:", err)


if __name__ == "__main__":
    unittest.main()
