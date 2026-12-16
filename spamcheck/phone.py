"""Offline phone-number parsing and metadata via the phonenumbers library."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional

import phonenumbers
from phonenumbers import PhoneNumberType, carrier, geocoder, timezone

DEFAULT_REGION = "US"

TYPE_LABELS = {
    PhoneNumberType.FIXED_LINE: "Fixed line",
    PhoneNumberType.MOBILE: "Mobile",
    PhoneNumberType.FIXED_LINE_OR_MOBILE: "Fixed line or mobile",
    PhoneNumberType.TOLL_FREE: "Toll-free",
    PhoneNumberType.PREMIUM_RATE: "Premium rate",
    PhoneNumberType.SHARED_COST: "Shared cost",
    PhoneNumberType.VOIP: "VoIP",
    PhoneNumberType.PERSONAL_NUMBER: "Personal number",
    PhoneNumberType.PAGER: "Pager",
    PhoneNumberType.UAN: "Universal access number",
    PhoneNumberType.VOICEMAIL: "Voicemail",
    PhoneNumberType.UNKNOWN: "Unknown",
}


class PhoneError(ValueError):
    """Raised when a phone number cannot be parsed or is not valid."""


@dataclass(frozen=True)
class PhoneInfo:
    e164: str
    international: str
    national: str
    region: str
    country: str
    area: str
    number_type: str
    carrier: str
    timezones: tuple[str, ...]
    is_voip: bool


def parse_phone(raw: str, default_region: str = DEFAULT_REGION):
    """Parse and validate a phone number.

    National-format numbers are interpreted using default_region (US by
    default). International numbers should include a leading +.
    """
    text = (raw or "").strip()
    if not text:
        raise PhoneError("Enter a phone number.")

    if text.startswith("00"):
        text = "+" + text[2:]

    try:
        number = phonenumbers.parse(text, default_region)
    except phonenumbers.NumberParseException as exc:
        raise PhoneError(
            "Could not parse that number. For non-US numbers, include "
            "the +country code."
        ) from exc

    if not phonenumbers.is_valid_number(number):
        raise PhoneError(
            "That phone number is not valid. For non-US numbers, include "
            "the +country code."
        )

    return number


def e164_of(number) -> str:
    """Return the E.164 form of a parsed phonenumbers PhoneNumber."""
    return phonenumbers.format_number(
        number, phonenumbers.PhoneNumberFormat.E164
    )


def _region_name(region: str, language: str = "en") -> str:
    """Look up a country name by region code without extra dependencies.

    phonenumbers can leave the country name blank for non-geographic
    numbers such as toll-free lines. Its locale table still knows the
    region, so resolve the same language fallback chain here.
    """
    data = geocoder.LOCALE_DATA.get(region)
    if not data:
        return ""

    name = data.get(language) or data.get("en") or ""
    seen = set()
    while name.startswith("*") and len(name) > 1:
        key = name[1:]
        if key in seen:
            return ""
        seen.add(key)
        name = data.get(key, "")
    return name


def describe_phone(number) -> PhoneInfo:
    """Return display metadata for a parsed phonenumbers PhoneNumber."""
    e164 = e164_of(number)
    international = phonenumbers.format_number(
        number, phonenumbers.PhoneNumberFormat.INTERNATIONAL
    )
    national = phonenumbers.format_number(
        number, phonenumbers.PhoneNumberFormat.NATIONAL
    )

    region = phonenumbers.region_code_for_number(number) or "Unknown"
    try:
        country = geocoder.country_name_for_number(number, "en")
    except Exception:
        country = ""
    if not country or country == region:
        country = _region_name(region) or country
    if not country:
        country = region

    # The assigned area of the number, not the device's location. For
    # toll-free and non-geographic ranges phonenumbers returns nothing,
    # so fall back to the country name.
    try:
        area = geocoder.description_for_number(number, "en").strip()
    except Exception:
        area = ""
    if not area:
        area = country

    try:
        timezones = tuple(timezone.time_zones_for_number(number))
    except Exception:
        timezones = ()

    raw_type = phonenumbers.number_type(number)
    number_type = TYPE_LABELS.get(raw_type)
    if not number_type:
        number_type = (
            PhoneNumberType.to_string(raw_type).replace("_", " ").title()
        )

    try:
        carrier_name = carrier.name_for_number(number, "en").strip()
    except Exception:
        carrier_name = ""
    if not carrier_name:
        carrier_name = "Unknown"

    return PhoneInfo(
        e164=e164,
        international=international,
        national=national,
        region=region,
        country=country,
        area=area,
        number_type=number_type,
        carrier=carrier_name,
        timezones=timezones,
        is_voip=raw_type == PhoneNumberType.VOIP,
    )


def format_timezones(timezones: Iterable[str]) -> str:
    """Short, phone-screen-friendly timezone label."""
    zones = tuple(timezones)
    if not zones:
        return "Unknown"
    if len(zones) <= 3:
        return ", ".join(zones)
    return f"Multiple ({len(zones)} zones)"


def normalize_e164(raw: str, default_region: str = DEFAULT_REGION) -> str:
    """Parse a number and return its E.164 form."""
    return e164_of(parse_phone(raw, default_region))


def is_truthy(value: Optional[str]) -> bool:
    """Interpret common yes/no CSV values."""
    if value is None:
        return False
    return str(value).strip().casefold() in {
        "1",
        "true",
        "t",
        "yes",
        "y",
    }
