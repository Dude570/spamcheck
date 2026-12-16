"""The user's local spam list, stored as an append-only CSV of events."""

from __future__ import annotations

import csv
import os
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

from .paths import spam_csv_path
from .phone import PhoneError, describe_phone, parse_phone
from .security import (
    MAX_CSV_BYTES,
    MAX_CSV_ROWS,
    clean_text,
    ensure_private_dir,
    ensure_private_file,
    escape_csv_cell,
    unescape_csv_cell,
)

CSV_FIELDS = ["number", "tag", "note", "timestamp"]

TAGS = [
    "car warranty",
    "IRS or tax",
    "fake bank",
    "tech support",
    "prize or lottery",
    "utility",
    "other",
]

_TAG_LOOKUP = {tag.casefold(): tag for tag in TAGS}
MAX_NOTE = 200


class SpamListError(ValueError):
    """Raised when the local spam-list CSV cannot be read or written."""


@dataclass(frozen=True)
class SpamEvent:
    number: str
    tag: str
    note: str
    timestamp: str


@dataclass
class SpamSummary:
    number: str
    count: int
    first_seen: str
    last_seen: str
    timestamps: List[str] = field(default_factory=list)
    tags: Counter = field(default_factory=Counter)
    notes: List[str] = field(default_factory=list)

    @property
    def latest_note(self) -> str:
        return self.notes[-1] if self.notes else ""


@dataclass
class SpamImportStats:
    imported: int
    invalid: int
    duplicates: int
    tag_fallbacks: int
    timestamp_fallbacks: int
    numbers: int


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _parse_timestamp(value: str) -> Optional[datetime]:
    text = (value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed


def _coerce_timestamp(value: Optional[str]) -> Tuple[str, bool]:
    parsed = _parse_timestamp(value or "")
    if parsed is None:
        return now_iso(), True
    return parsed.astimezone().isoformat(timespec="seconds"), False


def format_timestamp(value: str) -> str:
    parsed = _parse_timestamp(value)
    if parsed is None:
        return value or "unknown"
    return parsed.strftime("%Y-%m-%d %H:%M")


def match_tag(value: Optional[str]) -> Optional[str]:
    key = (value or "").strip().casefold()
    return _TAG_LOOKUP.get(key)


def normalize_tag(value: Optional[str]) -> str:
    return match_tag(value) or "other"


def clean_note(value: Optional[str]) -> str:
    return clean_text(value, MAX_NOTE)


def _find_number_column(fieldnames: Iterable[str]) -> Optional[str]:
    names = [name for name in fieldnames if name]
    for name in names:
        if "phone" in name.casefold():
            return name
    for name in names:
        if name.casefold().strip() == "number":
            return name
    return None


def _read_rows(path: Path, max_bytes: Optional[int] = None):
    if not path.exists():
        raise SpamListError(f"File not found: {path}")
    if not path.is_file():
        raise SpamListError(f"Not a regular file: {path}")

    if max_bytes is not None:
        try:
            size = path.stat().st_size
        except OSError as exc:
            raise SpamListError(f"Could not read {path}: {exc}") from exc
        if size > max_bytes:
            raise SpamListError(
                f"{path} is larger than {max_bytes // (1024 * 1024)} MB. "
                "Refusing to read it."
            )

    try:
        handle = path.open("r", encoding="utf-8-sig", newline="")
    except OSError as exc:
        raise SpamListError(f"Could not read {path}: {exc}") from exc

    with handle:
        try:
            reader = csv.DictReader(handle)
            fieldnames = reader.fieldnames or []
            if not fieldnames:
                raise SpamListError(f"{path} has no CSV header row.")

            rows = []
            for index, row in enumerate(reader, start=1):
                if index > MAX_CSV_ROWS:
                    raise SpamListError(
                        f"{path} has more than {MAX_CSV_ROWS:,} rows. "
                        "Refusing to read it."
                    )
                rows.append(row)
        except (csv.Error, UnicodeDecodeError) as exc:
            raise SpamListError(f"Could not parse {path}: {exc}") from exc
    return fieldnames, rows


def _ensure_csv(path: Path) -> None:
    ensure_private_dir(path.parent)
    created = not path.exists()

    if created or path.stat().st_size == 0:
        try:
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle, lineterminator="\n")
                writer.writerow(CSV_FIELDS)
        except OSError as exc:
            raise SpamListError(f"Could not create {path}: {exc}") from exc
        ensure_private_file(path)
        return

    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            header = next(csv.reader(handle), [])
    except OSError as exc:
        raise SpamListError(f"Could not read {path}: {exc}") from exc
    except (csv.Error, UnicodeDecodeError) as exc:
        raise SpamListError(f"Could not parse {path}: {exc}") from exc

    if header[: len(CSV_FIELDS)] != CSV_FIELDS:
        raise SpamListError(
            f"Unexpected CSV header in {path}. Expected: "
            + ",".join(CSV_FIELDS)
        )

    ensure_private_file(path)


def _append_events(events: Iterable[SpamEvent], path: Path) -> None:
    _ensure_csv(path)
    try:
        with path.open("a", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            for event in events:
                writer.writerow(
                    [
                        event.number,
                        event.tag,
                        escape_csv_cell(event.note),
                        event.timestamp,
                    ]
                )
    except OSError as exc:
        raise SpamListError(f"Could not write {path}: {exc}") from exc


def read_events(path: Optional[Path] = None) -> List[SpamEvent]:
    target = Path(path) if path is not None else spam_csv_path()
    if not target.exists() or target.stat().st_size == 0:
        return []

    fieldnames, rows = _read_rows(target)
    number_key = _find_number_column(fieldnames)
    if number_key is None:
        raise SpamListError(
            f"{target} needs a phone-number column (for example: number)."
        )

    tag_key = next(
        (name for name in fieldnames if name.casefold().strip() == "tag"),
        None,
    )
    note_key = next(
        (name for name in fieldnames if name.casefold().strip() == "note"),
        None,
    )
    timestamp_key = next(
        (
            name
            for name in fieldnames
            if name.casefold().strip() in {"timestamp", "date", "datetime"}
        ),
        None,
    )

    events: List[SpamEvent] = []
    for row in rows:
        raw_number = (row.get(number_key) or "").strip()
        if not raw_number:
            continue
        try:
            number = describe_phone(parse_phone(raw_number)).e164
        except PhoneError:
            continue

        timestamp, _ = _coerce_timestamp(
            row.get(timestamp_key) if timestamp_key else None
        )
        events.append(
            SpamEvent(
                number=number,
                tag=normalize_tag(row.get(tag_key) if tag_key else None),
                note=clean_note(
                    unescape_csv_cell(row.get(note_key) if note_key else None)
                ),
                timestamp=timestamp,
            )
        )
    return events


def append_event(
    raw_number: str,
    tag: Optional[str] = None,
    note: Optional[str] = None,
    timestamp: Optional[str] = None,
    path: Optional[Path] = None,
) -> SpamEvent:
    target = Path(path) if path is not None else spam_csv_path()

    number = describe_phone(parse_phone(raw_number)).e164
    event = SpamEvent(
        number=number,
        tag=normalize_tag(tag),
        note=clean_note(note),
        timestamp=_coerce_timestamp(timestamp)[0],
    )
    _append_events([event], target)
    return event


def aggregate(events: Iterable[SpamEvent]) -> Dict[str, SpamSummary]:
    grouped: Dict[str, List[SpamEvent]] = {}
    for event in events:
        grouped.setdefault(event.number, []).append(event)

    summaries: Dict[str, SpamSummary] = {}
    for number, items in grouped.items():
        ordered = sorted(
            items,
            key=lambda event: _parse_timestamp(event.timestamp)
            or datetime.min.replace(tzinfo=datetime.now().astimezone().tzinfo),
        )
        timestamps = [event.timestamp for event in ordered]
        tags = Counter(event.tag for event in ordered)
        notes = [event.note for event in ordered if event.note]
        summaries[number] = SpamSummary(
            number=number,
            count=len(ordered),
            first_seen=timestamps[0],
            last_seen=timestamps[-1],
            timestamps=timestamps,
            tags=tags,
            notes=notes,
        )
    return summaries


def load_summaries(path: Optional[Path] = None) -> Dict[str, SpamSummary]:
    return aggregate(read_events(path))


def lookup_summary(
    raw_number: str, path: Optional[Path] = None
) -> Optional[SpamSummary]:
    number = describe_phone(parse_phone(raw_number)).e164
    return load_summaries(path).get(number)


def import_shared_csv(
    source: Path, target: Optional[Path] = None
) -> SpamImportStats:
    source_path = Path(source).expanduser()
    target_path = Path(target) if target is not None else spam_csv_path()

    if source_path.resolve() == target_path.resolve():
        raise SpamListError("Source and destination are the same file.")

    fieldnames, rows = _read_rows(source_path, max_bytes=MAX_CSV_BYTES)
    number_key = _find_number_column(fieldnames)
    if number_key is None:
        raise SpamListError(
            f"{source_path} needs a phone-number column (for example: number)."
        )

    tag_key = next(
        (name for name in fieldnames if name.casefold().strip() == "tag"),
        None,
    )
    note_key = next(
        (name for name in fieldnames if name.casefold().strip() == "note"),
        None,
    )
    timestamp_key = next(
        (
            name
            for name in fieldnames
            if name.casefold().strip() in {"timestamp", "date", "datetime"}
        ),
        None,
    )

    existing = read_events(target_path)
    seen: Set[Tuple[str, str, str, str]] = {
        (event.number, event.tag, event.note, event.timestamp)
        for event in existing
    }

    new_events: List[SpamEvent] = []
    invalid = 0
    duplicates = 0
    tag_fallbacks = 0
    timestamp_fallbacks = 0
    imported_numbers: Set[str] = set()

    for row in rows:
        raw_number = (row.get(number_key) or "").strip()
        try:
            number = describe_phone(parse_phone(raw_number)).e164
        except PhoneError:
            invalid += 1
            continue

        raw_tag = row.get(tag_key) if tag_key else None
        matched_tag = match_tag(raw_tag)
        if (raw_tag or "").strip() and matched_tag is None:
            tag_fallbacks += 1
        tag = matched_tag or "other"

        note = clean_note(
            unescape_csv_cell(row.get(note_key) if note_key else None)
        )
        timestamp, fallback = _coerce_timestamp(
            row.get(timestamp_key) if timestamp_key else None
        )
        if fallback:
            timestamp_fallbacks += 1

        key = (number, tag, note, timestamp)
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        imported_numbers.add(number)
        new_events.append(
            SpamEvent(
                number=number,
                tag=tag,
                note=note,
                timestamp=timestamp,
            )
        )

    if new_events:
        _append_events(new_events, target_path)

    return SpamImportStats(
        imported=len(new_events),
        invalid=invalid,
        duplicates=duplicates,
        tag_fallbacks=tag_fallbacks,
        timestamp_fallbacks=timestamp_fallbacks,
        numbers=len(imported_numbers),
    )


def export_shared_csv(
    destination: Path, source: Optional[Path] = None
) -> Tuple[int, int]:
    source_path = Path(source) if source is not None else spam_csv_path()
    dest_path = Path(destination).expanduser()

    if source_path.resolve() == dest_path.resolve():
        raise SpamListError("Source and destination are the same file.")

    events = read_events(source_path)
    dest_path.parent.mkdir(parents=True, exist_ok=True)

    handle = None
    temp_name = ""
    try:
        handle = tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            newline="",
            prefix=".spamcheck-",
            suffix=".csv",
            dir=str(dest_path.parent),
            delete=False,
        )
        temp_name = handle.name
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(CSV_FIELDS)
        for event in events:
            writer.writerow(
                [
                    event.number,
                    event.tag,
                    escape_csv_cell(event.note),
                    event.timestamp,
                ]
            )
        handle.close()
        handle = None
        os.replace(temp_name, dest_path)
        ensure_private_file(dest_path)
    except OSError as exc:
        raise SpamListError(f"Could not export to {dest_path}: {exc}") from exc
    finally:
        if handle is not None:
            handle.close()
        if temp_name and os.path.exists(temp_name):
            try:
                os.unlink(temp_name)
            except OSError:
                pass

    return len(events), len({event.number for event in events})
