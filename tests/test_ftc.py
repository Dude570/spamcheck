"""Tests for FTC CSV import and SQLite lookups."""

from __future__ import annotations

import csv
import os
import tempfile
import unittest
from pathlib import Path

from spamcheck.ftc import (
    FtcImportError,
    ftc_totals,
    import_ftc_csv,
    lookup_ftc,
)
from spamcheck.paths import ftc_db_path

FTC_HEADER = [
    "Company_Phone_Number",
    "Created_Date",
    "Violation_Date",
    "Consumer_City",
    "Consumer_State",
    "Consumer_Area_Code",
    "Subject",
    "Recorded_Message_Or_Robocall",
]


class FtcTestCase(unittest.TestCase):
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

    def _write_ftc_file(self, name="ftc.csv"):
        path = self.home / name
        rows = [
            {
                "Company_Phone_Number": "2025550123",
                "Created_Date": "2026-12-08 00:01:06",
                "Violation_Date": "2026-12-04 17:48:00",
                "Consumer_City": "Washington",
                "Consumer_State": "DC",
                "Consumer_Area_Code": "202",
                "Subject": "Car warranty",
                "Recorded_Message_Or_Robocall": "Y",
            },
            {
                "Company_Phone_Number": "2025550123",
                "Created_Date": "2026-12-08 00:02:06",
                "Violation_Date": "2026-12-04 17:49:00",
                "Consumer_City": "Washington",
                "Consumer_State": "DC",
                "Consumer_Area_Code": "202",
                "Subject": "Car warranty",
                "Recorded_Message_Or_Robocall": "Y",
            },
            {
                "Company_Phone_Number": "2025550123",
                "Created_Date": "2026-12-08 00:03:06",
                "Violation_Date": "2026-12-04 17:50:00",
                "Consumer_City": "Washington",
                "Consumer_State": "DC",
                "Consumer_Area_Code": "202",
                "Subject": "IRS or tax",
                "Recorded_Message_Or_Robocall": "N",
            },
            {
                "Company_Phone_Number": "+14155552671",
                "Created_Date": "2026-12-08 00:04:06",
                "Violation_Date": "2026-12-04 17:51:00",
                "Consumer_City": "San Francisco",
                "Consumer_State": "CA",
                "Consumer_Area_Code": "415",
                "Subject": "IRS or tax",
                "Recorded_Message_Or_Robocall": "Y",
            },
            {
                "Company_Phone_Number": "not-a-number",
                "Created_Date": "2026-12-08 00:05:06",
                "Violation_Date": "2026-12-04 17:52:00",
                "Consumer_City": "",
                "Consumer_State": "CA",
                "Consumer_Area_Code": "415",
                "Subject": "Other",
                "Recorded_Message_Or_Robocall": "Y",
            },
            {
                "Company_Phone_Number": "",
                "Created_Date": "2026-12-08 00:06:06",
                "Violation_Date": "2026-12-04 17:53:00",
                "Consumer_City": "",
                "Consumer_State": "CA",
                "Consumer_Area_Code": "415",
                "Subject": "Other",
                "Recorded_Message_Or_Robocall": "Y",
            },
        ]
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(
                handle, fieldnames=FTC_HEADER, lineterminator="\n"
            )
            writer.writeheader()
            writer.writerows(rows)
        return path


class FtcImportTests(FtcTestCase):
    def test_empty_database(self):
        totals = ftc_totals()
        self.assertEqual(totals.numbers, 0)
        self.assertEqual(totals.complaints, 0)
        self.assertEqual(totals.robocalls, 0)
        self.assertIsNone(lookup_ftc("+1 202 555 0123"))
        self.assertFalse(ftc_db_path().exists())

    def test_import_detects_columns_and_counts(self):
        summary = import_ftc_csv(self._write_ftc_file())

        self.assertEqual(summary.rows, 6)
        self.assertEqual(summary.imported, 4)
        self.assertEqual(summary.skipped, 2)
        self.assertEqual(summary.unique_numbers, 2)
        self.assertEqual(summary.robocalls_added, 3)
        self.assertEqual(summary.top_subject, "Car warranty")
        self.assertEqual(summary.totals.numbers, 2)
        self.assertEqual(summary.totals.complaints, 4)
        self.assertEqual(summary.totals.robocalls, 3)

        first = lookup_ftc("202-555-0123")
        self.assertIsNotNone(first)
        self.assertEqual(first.number, "+12025550123")
        self.assertEqual(first.complaints, 3)
        self.assertEqual(first.robocalls, 2)
        self.assertEqual(first.top_subject, "Car warranty")

        second = lookup_ftc("+14155552671")
        self.assertIsNotNone(second)
        self.assertEqual(second.complaints, 1)
        self.assertEqual(second.robocalls, 1)
        self.assertEqual(second.top_subject, "IRS or tax")

        self.assertIsNone(lookup_ftc("+12025550199"))
        self.assertTrue(ftc_db_path().exists())

    def test_additional_files_add_to_totals(self):
        path = self._write_ftc_file()
        import_ftc_csv(path)
        summary = import_ftc_csv(path)

        self.assertEqual(summary.totals.numbers, 2)
        self.assertEqual(summary.totals.complaints, 8)
        self.assertEqual(summary.totals.robocalls, 6)
        record = lookup_ftc("+12025550123")
        self.assertEqual(record.complaints, 6)
        self.assertEqual(record.robocalls, 4)

    def test_subject_and_robocall_columns_are_optional(self):
        path = self.home / "minimal.csv"
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(["Phone Number", "Notes"])
            writer.writerow(["2025550123.0", "no extra columns"])
        summary = import_ftc_csv(path)

        self.assertEqual(summary.imported, 1)
        self.assertEqual(summary.robocalls_added, 0)
        self.assertIsNone(summary.top_subject)
        record = lookup_ftc("+12025550123")
        self.assertEqual(record.complaints, 1)
        self.assertEqual(record.robocalls, 0)
        self.assertIsNone(record.top_subject)

    def test_missing_phone_column(self):
        path = self.home / "wrong.csv"
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(["Number", "Subject"])
            writer.writerow(["2025550123", "Other"])
        with self.assertRaises(FtcImportError):
            import_ftc_csv(path)
        self.assertFalse(ftc_db_path().exists())

    def test_missing_file(self):
        with self.assertRaises(FtcImportError):
            import_ftc_csv(self.home / "missing.csv")


if __name__ == "__main__":
    unittest.main()
