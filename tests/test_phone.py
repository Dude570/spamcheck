"""Tests for offline phone parsing and metadata."""

from __future__ import annotations

import unittest

from spamcheck.phone import (
    PhoneError,
    describe_phone,
    e164_of,
    format_timezones,
    is_truthy,
    normalize_e164,
    parse_phone,
)


class PhoneParsingTests(unittest.TestCase):
    def test_us_national_format(self):
        self.assertEqual(normalize_e164("(202) 555-0123"), "+12025550123")

    def test_us_number_with_leading_one(self):
        self.assertEqual(normalize_e164("1-202-555-0123"), "+12025550123")

    def test_international_format(self):
        self.assertEqual(normalize_e164("+44 20 7946 0958"), "+442079460958")

    def test_double_zero_prefix(self):
        self.assertEqual(normalize_e164("00442079460958"), "+442079460958")

    def test_extension_is_ignored(self):
        self.assertEqual(normalize_e164("+1 202 555 0123 ext. 9"), "+12025550123")

    def test_invalid_number(self):
        with self.assertRaises(PhoneError):
            normalize_e164("12345")

    def test_blank_number(self):
        with self.assertRaises(PhoneError):
            normalize_e164("   ")

    def test_garbage(self):
        with self.assertRaises(PhoneError):
            normalize_e164("not a phone number")

    def test_describe_us_number(self):
        info = describe_phone(parse_phone("+1 202 555 0123"))
        self.assertEqual(info.e164, "+12025550123")
        self.assertEqual(info.region, "US")
        self.assertEqual(info.country, "United States")
        self.assertIn("line", info.number_type.lower())
        self.assertTrue(info.carrier)

    def test_describe_indian_mobile(self):
        info = describe_phone(parse_phone("+91 98765 43210"))
        self.assertEqual(info.region, "IN")
        self.assertEqual(info.country, "India")
        self.assertEqual(info.number_type, "Mobile")
        self.assertTrue(info.carrier)

    def test_describe_toll_free_country(self):
        info = describe_phone(parse_phone("+1 800 225 5288"))
        self.assertEqual(info.region, "US")
        self.assertEqual(info.country, "United States")
        self.assertEqual(info.number_type, "Toll-free")

    def test_describe_includes_area_and_timezone(self):
        info = describe_phone(parse_phone("+1 202 555 0123"))
        self.assertEqual(info.national, "(202) 555-0123")
        self.assertIn("Washington", info.area)
        self.assertEqual(info.timezones, ("America/New_York",))
        self.assertFalse(info.is_voip)

    def test_describe_detects_voip(self):
        info = describe_phone(parse_phone("+44 560 000 0000"))
        self.assertEqual(info.number_type, "VoIP")
        self.assertTrue(info.is_voip)

    def test_describe_non_geographic_timezones(self):
        info = describe_phone(parse_phone("+1 800 225 5288"))
        self.assertGreater(len(info.timezones), 3)
        self.assertEqual(
            format_timezones(info.timezones),
            f"Multiple ({len(info.timezones)} zones)",
        )

    def test_format_timezones_short_list(self):
        self.assertEqual(format_timezones([]), "Unknown")
        self.assertEqual(format_timezones(["Europe/London"]), "Europe/London")
        self.assertEqual(
            format_timezones(["America/New_York", "America/Chicago"]),
            "America/New_York, America/Chicago",
        )

    def test_e164_of(self):
        number = parse_phone("+1 415 555 2671")
        self.assertEqual(e164_of(number), "+14155552671")

    def test_truthy_values(self):
        for value in ["Y", "yes", "1", "true", " T "]:
            self.assertTrue(is_truthy(value), value)
        for value in ["N", "no", "0", "false", "", None]:
            self.assertFalse(is_truthy(value), value)


if __name__ == "__main__":
    unittest.main()
