"""Security hardening tests: CSV injection, escapes, limits, and modes."""

from __future__ import annotations

import csv
import io
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from spamcheck import ui
from spamcheck.ftc import FtcImportError, import_ftc_csv, lookup_ftc
from spamcheck.paths import ftc_db_path, spam_csv_path
from spamcheck.security import (
    MAX_CSV_BYTES,
    clean_text,
    escape_csv_cell,
    unescape_csv_cell,
)
from spamcheck.spam_store import (
    SpamListError,
    append_event,
    export_shared_csv,
    import_shared_csv,
    load_summaries,
)


class SecurityTestCase(unittest.TestCase):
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

    def _write_csv(self, path, header, rows):
        with Path(path).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(header)
            writer.writerows(rows)

    def _write_ftc_file(self, path):
        self._write_csv(
            path,
            ["Phone Number", "Subject", "Recorded_Message_Or_Robocall"],
            [["2025550123", "Car warranty", "Y"]],
        )


class TextCleaningTests(unittest.TestCase):
    def test_clean_text_removes_ansi_and_control_characters(self):
        raw = (
            "\x1b[31mred\x1b[0m"
            "\x1b]0;window title\x07"
            " \x00note\twith\nspaces"
        )
        self.assertEqual(clean_text(raw), "red note with spaces")

    def test_clean_text_removes_bidi_overrides(self):
        self.assertEqual(clean_text("safe\u202eevil"), "safeevil")

    def test_clean_text_collapses_and_limits(self):
        self.assertEqual(clean_text("  abc \n def  "), "abc def")
        self.assertEqual(clean_text("abcdef", 3), "abc")

    def test_ui_field_never_prints_terminal_escapes(self):
        stream = io.StringIO()
        ui.field("Note", "\x1b[31mred\x1b[0m", stream=stream)
        self.assertNotIn("\x1b", stream.getvalue())
        self.assertIn("Note: red", stream.getvalue())


class CsvCellEscapingTests(SecurityTestCase):
    def test_escape_and_unescape_round_trip(self):
        values = [
            "=1+1",
            "+cmd|' /C calc'!A0",
            "-2+3",
            "@SUM(A1)",
            "'=literal",
            "'plain",
            "plain text",
            "",
        ]
        for value in values:
            escaped = escape_csv_cell(value)
            if value.startswith(("=", "+", "-", "@", "'")):
                self.assertEqual(escaped, "'" + value)
            else:
                self.assertEqual(escaped, value)
            self.assertEqual(unescape_csv_cell(escaped), value)

    def test_export_neutralizes_formulas_and_round_trips(self):
        notes = [
            '=HYPERLINK("http://example.invalid","click")',
            "@SUM(1)",
            "+cmd|' /C calc'!A0",
            "-2+3",
            "'=literal",
        ]
        for note in notes:
            append_event("+1 202 555 0123", tag="other", note=note)

        destination = self.home / "export.csv"
        export_shared_csv(destination)
        with destination.open("r", encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))

        self.assertEqual([row["number"] for row in rows], ["+12025550123"] * 5)
        for row, note in zip(rows, notes):
            self.assertEqual(row["note"], "'" + note)
            self.assertFalse(row["note"].startswith(("=", "@")))

        # The internal file is also stored in a spreadsheet-safe form.
        with spam_csv_path().open("r", encoding="utf-8", newline="") as handle:
            internal = list(csv.DictReader(handle))
        self.assertEqual(
            [row["note"] for row in internal],
            ["'" + note for note in notes],
        )

        target = self.home / "roundtrip.csv"
        stats = import_shared_csv(destination, target)
        self.assertEqual(stats.imported, 5)
        self.assertEqual(stats.invalid, 0)
        self.assertEqual(load_summaries(target)["+12025550123"].notes, notes)
        self.assertEqual(load_summaries()["+12025550123"].notes, notes)

    def test_import_strips_terminal_escapes_from_notes(self):
        source = self.home / "ansi.csv"
        self._write_csv(
            source,
            ["number", "tag", "note", "timestamp"],
            [
                [
                    "+1 202 555 0123",
                    "other",
                    "\x1b[31mred\x1b[0m\x1b]0;title\x07 note",
                    "2026-01-01T00:00:00+00:00",
                ]
            ],
        )
        target = self.home / "target.csv"
        stats = import_shared_csv(source, target)
        self.assertEqual(stats.imported, 1)
        summary = load_summaries(target)["+12025550123"]
        self.assertEqual(summary.latest_note, "red note")


class InputLimitTests(SecurityTestCase):
    def test_import_rejects_invalid_utf8(self):
        source = self.home / "bad.csv"
        source.write_bytes(b"number\n\xff\xfe\n")
        with self.assertRaises(SpamListError):
            import_shared_csv(source, self.home / "target.csv")

    def test_import_rejects_non_regular_file(self):
        source = self.home / "a-directory"
        source.mkdir()
        with self.assertRaises(SpamListError):
            import_shared_csv(source, self.home / "target.csv")

    def test_import_rejects_oversized_file(self):
        source = self.home / "huge.csv"
        with source.open("wb") as handle:
            handle.truncate(MAX_CSV_BYTES + 1)
        with self.assertRaises(SpamListError):
            import_shared_csv(source, self.home / "target.csv")

    def test_import_rejects_too_many_rows(self):
        source = self.home / "many.csv"
        self._write_csv(
            source,
            ["number"],
            [["+1 202 555 0123"] for _ in range(5)],
        )
        with mock.patch("spamcheck.spam_store.MAX_CSV_ROWS", 2):
            with self.assertRaises(SpamListError):
                import_shared_csv(source, self.home / "target.csv")

    def test_ftc_import_rejects_invalid_utf8(self):
        source = self.home / "bad-ftc.csv"
        source.write_bytes(b"Phone Number\n\xff\n")
        with self.assertRaises(FtcImportError):
            import_ftc_csv(source)

    def test_ftc_import_rejects_oversized_file(self):
        source = self.home / "huge-ftc.csv"
        with source.open("wb") as handle:
            handle.truncate(MAX_CSV_BYTES + 1)
        with self.assertRaises(FtcImportError):
            import_ftc_csv(source)


class PrivacyTests(SecurityTestCase):
    def test_spam_list_is_owner_only_and_fixed_if_loosened(self):
        append_event("+1 202 555 0123")
        path = spam_csv_path()
        os.chmod(path, 0o644)
        append_event("+1 202 555 0123")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_new_data_directory_is_owner_only(self):
        data_dir = self.home / "nested"
        os.environ["SPAMCHECK_HOME"] = str(data_dir)
        append_event("+1 202 555 0123")
        self.assertEqual(stat.S_IMODE(data_dir.stat().st_mode), 0o700)
        self.assertEqual(
            stat.S_IMODE(spam_csv_path().stat().st_mode), 0o600
        )

    def test_ftc_database_is_owner_only(self):
        source = self.home / "ftc.csv"
        self._write_ftc_file(source)
        import_ftc_csv(source)
        self.assertEqual(stat.S_IMODE(ftc_db_path().stat().st_mode), 0o600)

    def test_ftc_subject_strips_terminal_escapes(self):
        source = self.home / "ansi-ftc.csv"
        self._write_csv(
            source,
            ["Phone Number", "Subject", "Recorded_Message_Or_Robocall"],
            [["2025550123", "\x1b[31mIRS\x1b[0m\x1b]0;x\x07 tax", "Y"]],
        )
        summary = import_ftc_csv(source)
        self.assertEqual(summary.top_subject, "IRS tax")
        record = lookup_ftc("+12025550123")
        self.assertEqual(record.top_subject, "IRS tax")


if __name__ == "__main__":
    unittest.main()
