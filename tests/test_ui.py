"""Tests for terminal helpers, banner width and colors."""

from __future__ import annotations

import io
import os
import sys
import unittest

from spamcheck import ui


class TtyBuffer(io.StringIO):
    def isatty(self):
        return True


class BannerTests(unittest.TestCase):
    def _without_no_color(self):
        old = os.environ.pop("NO_COLOR", None)
        self.addCleanup(self._restore_no_color, old)

    def _restore_no_color(self, old):
        if old is None:
            os.environ.pop("NO_COLOR", None)
        else:
            os.environ["NO_COLOR"] = old

    def test_banner_lines_are_narrow_and_branded(self):
        stream = io.StringIO()
        ui.print_banner(stream)
        text = stream.getvalue()
        lines = text.splitlines()
        self.assertTrue(lines)
        for line in lines:
            self.assertLess(len(line), 60, line)
        self.assertIn("by Dude570", text)
        self.assertIn("v1.0.1", text)
        self.assertTrue(ui.banner_width_ok())

    def test_banner_is_cyan_and_yellow_on_a_tty(self):
        self._without_no_color()
        stream = TtyBuffer()
        ui.print_banner(stream)
        text = stream.getvalue()
        self.assertIn("\033[1;36m", text)
        self.assertIn("\033[1;33m", text)
        self.assertIn("\033[0m", text)

    def test_no_color_disables_ansi(self):
        old = os.environ.get("NO_COLOR")
        os.environ["NO_COLOR"] = "1"
        self.addCleanup(self._restore_no_color, old)
        stream = TtyBuffer()
        ui.print_banner(stream)
        self.assertNotIn("\033[", stream.getvalue())

    def test_report_links(self):
        stream = io.StringIO()
        ui.print_report_links(stream)
        text = stream.getvalue()
        for link in [
            "https://reportfraud.ftc.gov",
            "https://www.donotcall.gov",
            "https://consumercomplaints.fcc.gov",
            "7726",
        ]:
            self.assertIn(link, text)

    def test_unverified_note(self):
        stream = io.StringIO()
        ui.print_unverified_note(stream)
        text = " ".join(stream.getvalue().lower().split())
        self.assertIn("unverified", text)
        self.assertIn("not prove", text)


class StatusColorTests(unittest.TestCase):
    def setUp(self):
        self._old_stdout = sys.stdout
        self._old_no_color = os.environ.pop("NO_COLOR", None)
        sys.stdout = TtyBuffer()
        self.addCleanup(self._restore)

    def _restore(self):
        sys.stdout = self._old_stdout
        if self._old_no_color is not None:
            os.environ["NO_COLOR"] = self._old_no_color

    def test_reported_is_red(self):
        self.assertEqual(
            ui.status_text("REPORTED"), "\033[1;31mREPORTED\033[0m"
        )

    def test_seen_before_is_yellow(self):
        self.assertEqual(
            ui.status_text("SEEN BEFORE"), "\033[1;33mSEEN BEFORE\033[0m"
        )

    def test_no_reports_is_green(self):
        self.assertEqual(
            ui.status_text("NO REPORTS"), "\033[1;32mNO REPORTS\033[0m"
        )

    def test_unknown_status_is_plain(self):
        self.assertEqual(ui.status_text("MAYBE"), "MAYBE")


if __name__ == "__main__":
    unittest.main()
