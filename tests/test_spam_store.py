"""Tests for the user's append-only spam-list CSV."""

from __future__ import annotations

import csv
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from spamcheck.paths import spam_csv_path
from spamcheck.phone import PhoneError
from spamcheck.spam_store import (
    CSV_FIELDS,
    SpamListError,
    append_event,
    export_shared_csv,
    import_shared_csv,
    load_summaries,
    read_events,
)


class SpamStoreTestCase(unittest.TestCase):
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


class SpamStoreTests(SpamStoreTestCase):
    def test_append_and_count_again(self):
        first = append_event(
            "(202) 555-0123",
            tag="car warranty",
            note="  warranty   spam ",
            timestamp="2026-01-01T10:00:00+00:00",
        )
        second = append_event(
            "+1 202 555 0123",
            tag="fake bank",
            note="second call",
            timestamp="2026-01-02T10:00:00+00:00",
        )

        self.assertEqual(first.number, "+12025550123")
        self.assertEqual(first.tag, "car warranty")
        self.assertEqual(first.note, "warranty spam")
        self.assertEqual(second.number, "+12025550123")

        path = spam_csv_path()
        self.assertTrue(path.exists())
        with path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            self.assertEqual(reader.fieldnames, CSV_FIELDS)
            rows = list(reader)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["number"], "+12025550123")

        summary = load_summaries()["+12025550123"]
        self.assertEqual(summary.count, 2)
        self.assertEqual(summary.tags["car warranty"], 1)
        self.assertEqual(summary.tags["fake bank"], 1)
        self.assertEqual(summary.latest_note, "second call")
        self.assertEqual(len(summary.timestamps), 2)
        self.assertLess(
            datetime.fromisoformat(summary.first_seen),
            datetime.fromisoformat(summary.last_seen),
        )

    def test_unknown_tag_becomes_other(self):
        event = append_event("+1 202 555 0124", tag="mystery tag")
        self.assertEqual(event.tag, "other")

    def test_note_is_cleaned_and_limited(self):
        event = append_event(
            "+1 202 555 0124",
            note="  hello \n world  " + "x" * 250,
        )
        self.assertEqual(len(event.note), 200)
        self.assertTrue(event.note.startswith("hello world"))

    def test_invalid_number_is_not_saved(self):
        with self.assertRaises(PhoneError):
            append_event("12345")
        self.assertFalse(spam_csv_path().exists())
        self.assertEqual(read_events(), [])

    def test_empty_list(self):
        self.assertEqual(read_events(), [])
        self.assertEqual(load_summaries(), {})

    def test_empty_csv_file_is_an_empty_list(self):
        spam_csv_path().parent.mkdir(parents=True, exist_ok=True)
        spam_csv_path().touch()
        self.assertEqual(read_events(), [])
        append_event("+1 202 555 0123")
        self.assertEqual(len(read_events()), 1)

    def test_import_shared_csv_and_skip_duplicates(self):
        source = self.home / "shared.csv"
        self._write_csv(
            source,
            ["Phone Number", "Tag", "Note", "Date"],
            [
                [
                    "+1 202 555 0123",
                    "car warranty",
                    "warranty",
                    "2026-02-01T10:00:00+00:00",
                ],
                [
                    "+1 202 555 0123",
                    "fake bank",
                    "bank",
                    "2026-02-02T10:00:00+00:00",
                ],
                [
                    "+1 415 555 2671",
                    "mystery",
                    "tag fallback",
                    "2026-02-03T10:00:00+00:00",
                ],
                [
                    "not-a-number",
                    "utility",
                    "bad row",
                    "2026-02-04T10:00:00+00:00",
                ],
            ],
        )
        target = self.home / "target.csv"

        stats = import_shared_csv(source, target)
        self.assertEqual(stats.imported, 3)
        self.assertEqual(stats.invalid, 1)
        self.assertEqual(stats.numbers, 2)
        self.assertEqual(stats.tag_fallbacks, 1)
        self.assertEqual(stats.duplicates, 0)
        self.assertEqual(stats.timestamp_fallbacks, 0)

        summaries = load_summaries(target)
        self.assertEqual(summaries["+12025550123"].count, 2)
        self.assertEqual(summaries["+14155552671"].tags["other"], 1)
        self.assertEqual(len(read_events(target)), 3)

        again = import_shared_csv(source, target)
        self.assertEqual(again.imported, 0)
        self.assertEqual(again.duplicates, 3)
        self.assertEqual(again.invalid, 1)
        self.assertEqual(len(read_events(target)), 3)

    def test_import_defaults_missing_metadata(self):
        source = self.home / "minimal.csv"
        self._write_csv(source, ["phone"], [["+1 202 555 0123"]])
        target = self.home / "minimal-target.csv"

        stats = import_shared_csv(source, target)
        self.assertEqual(stats.imported, 1)
        self.assertEqual(stats.tag_fallbacks, 0)
        self.assertEqual(stats.timestamp_fallbacks, 1)

        summary = load_summaries(target)["+12025550123"]
        self.assertEqual(summary.tags["other"], 1)
        self.assertTrue(summary.first_seen)

    def test_import_requires_phone_column(self):
        source = self.home / "wrong.csv"
        self._write_csv(source, ["name"], [["Alice"]])
        with self.assertRaises(SpamListError):
            import_shared_csv(source, self.home / "target.csv")

    def test_import_missing_file(self):
        with self.assertRaises(SpamListError):
            import_shared_csv(self.home / "missing.csv")

    def test_import_same_file(self):
        append_event("+1 202 555 0123")
        with self.assertRaises(SpamListError):
            import_shared_csv(spam_csv_path())

    def test_export_round_trip(self):
        append_event(
            "+1 202 555 0123",
            tag="car warranty",
            note="first",
            timestamp="2026-03-01T10:00:00+00:00",
        )
        append_event(
            "+1 202 555 0123",
            tag="utility",
            note="second",
            timestamp="2026-03-02T10:00:00+00:00",
        )
        destination = self.home / "export.csv"

        count, numbers = export_shared_csv(destination)
        self.assertEqual(count, 2)
        self.assertEqual(numbers, 1)
        with destination.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            self.assertEqual(reader.fieldnames, CSV_FIELDS)
            rows = list(reader)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["tag"], "car warranty")

        target = self.home / "roundtrip.csv"
        stats = import_shared_csv(destination, target)
        self.assertEqual(stats.imported, 2)
        self.assertEqual(stats.numbers, 1)
        self.assertEqual(load_summaries(target)["+12025550123"].count, 2)

    def test_export_empty_list(self):
        destination = self.home / "empty.csv"
        count, numbers = export_shared_csv(destination)
        self.assertEqual((count, numbers), (0, 0))
        with destination.open("r", encoding="utf-8", newline="") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(rows, [CSV_FIELDS])

    def test_export_same_file(self):
        append_event("+1 202 555 0123")
        with self.assertRaises(SpamListError):
            export_shared_csv(spam_csv_path())

    def test_unexpected_header_is_rejected(self):
        spam_csv_path().write_text("name,tag\nAlice,car warranty\n", encoding="utf-8")
        with self.assertRaises(SpamListError):
            read_events()
        with self.assertRaises(SpamListError):
            append_event("+1 202 555 0123")


if __name__ == "__main__":
    unittest.main()
