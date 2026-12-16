"""FTC Do Not Call reported-calls CSV import and SQLite lookups."""

from __future__ import annotations

import csv
import sqlite3
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

from .paths import ftc_db_path
from .phone import PhoneError, e164_of, is_truthy, parse_phone
from .security import (
    MAX_CSV_BYTES,
    MAX_CSV_ROWS,
    clean_text,
    ensure_private_dir,
    ensure_private_file,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS ftc_numbers (
    number TEXT PRIMARY KEY,
    complaints INTEGER NOT NULL DEFAULT 0,
    robocalls INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS ftc_subjects (
    number TEXT NOT NULL,
    subject TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (number, subject)
);
"""


class FtcImportError(ValueError):
    """Raised when an FTC CSV cannot be imported."""


@dataclass(frozen=True)
class FtcRecord:
    number: str
    complaints: int
    robocalls: int
    top_subject: Optional[str]


@dataclass(frozen=True)
class FtcTotals:
    numbers: int
    complaints: int
    robocalls: int


@dataclass(frozen=True)
class FtcImportSummary:
    rows: int
    imported: int
    skipped: int
    unique_numbers: int
    robocalls_added: int
    top_subject: Optional[str]
    totals: FtcTotals


def _connect(db_path: Optional[Path] = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path is not None else ftc_db_path()
    ensure_private_dir(path.parent)
    connection = sqlite3.connect(str(path), timeout=10)
    ensure_private_file(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.executescript(SCHEMA)
    return connection


def _find_column(fieldnames: Iterable[str], needle: str) -> Optional[str]:
    for name in fieldnames:
        if name and needle in name.casefold():
            return name
    return None


def _clean_phone(value: object) -> str:
    text = clean_text(value)
    if text.endswith(".0") and text[:-2].isdigit():
        text = text[:-2]
    return text


def _clean_subject(value: object) -> str:
    return clean_text(value, 200)


def import_ftc_csv(
    source: Path, db_path: Optional[Path] = None
) -> FtcImportSummary:
    source_path = Path(source).expanduser()
    if not source_path.exists():
        raise FtcImportError(f"File not found: {source_path}")
    if not source_path.is_file():
        raise FtcImportError(f"Not a regular file: {source_path}")

    try:
        size = source_path.stat().st_size
    except OSError as exc:
        raise FtcImportError(f"Could not read {source_path}: {exc}") from exc
    if size > MAX_CSV_BYTES:
        raise FtcImportError(
            f"{source_path} is larger than "
            f"{MAX_CSV_BYTES // (1024 * 1024)} MB. Refusing to read it."
        )

    complaints: Counter = Counter()
    robocalls: Counter = Counter()
    subjects: Counter = Counter()
    rows = 0
    imported = 0

    try:
        handle = source_path.open("r", encoding="utf-8-sig", newline="")
    except OSError as exc:
        raise FtcImportError(f"Could not read {source_path}: {exc}") from exc

    with handle:
        try:
            sample = handle.read(8192)
            handle.seek(0)
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
            except csv.Error:
                dialect = csv.excel

            reader = csv.DictReader(handle, dialect=dialect)
            fieldnames = reader.fieldnames or []
            if not fieldnames:
                raise FtcImportError(f"{source_path} has no CSV header row.")

            phone_key = _find_column(fieldnames, "phone")
            if phone_key is None:
                raise FtcImportError(
                    "No phone column found. Headers seen: "
                    + ", ".join(clean_text(name) for name in fieldnames)
                )

            subject_key = _find_column(fieldnames, "subject")
            robocall_key = _find_column(fieldnames, "robocall")

            for row in reader:
                rows += 1
                if rows > MAX_CSV_ROWS:
                    raise FtcImportError(
                        f"{source_path} has more than "
                        f"{MAX_CSV_ROWS:,} rows. Refusing to read it."
                    )
                raw_phone = _clean_phone(row.get(phone_key))
                if not raw_phone:
                    continue
                try:
                    number = parse_phone(raw_phone)
                except PhoneError:
                    continue

                e164 = e164_of(number)
                imported += 1
                complaints[e164] += 1

                if robocall_key is not None and is_truthy(
                    row.get(robocall_key)
                ):
                    robocalls[e164] += 1

                if subject_key is not None:
                    subject = _clean_subject(row.get(subject_key))
                    if subject:
                        subjects[(e164, subject)] += 1
        except (csv.Error, UnicodeDecodeError) as exc:
            raise FtcImportError(
                f"Could not parse {source_path}: {exc}"
            ) from exc

    try:
        connection = _connect(db_path)
    except sqlite3.Error as exc:
        raise FtcImportError(f"Could not open FTC database: {exc}") from exc

    try:
        with connection:
            for number, count in complaints.items():
                connection.execute(
                    """
                    INSERT INTO ftc_numbers (number, complaints, robocalls)
                    VALUES (?, ?, ?)
                    ON CONFLICT(number) DO UPDATE SET
                        complaints = complaints + excluded.complaints,
                        robocalls = robocalls + excluded.robocalls
                    """,
                    (number, count, robocalls.get(number, 0)),
                )
            for (number, subject), count in subjects.items():
                connection.execute(
                    """
                    INSERT INTO ftc_subjects (number, subject, count)
                    VALUES (?, ?, ?)
                    ON CONFLICT(number, subject) DO UPDATE SET
                        count = count + excluded.count
                    """,
                    (number, subject, count),
                )
        totals = _totals_for(connection)
    except sqlite3.Error as exc:
        raise FtcImportError(f"Could not update FTC database: {exc}") from exc
    finally:
        connection.close()

    subject_totals: Counter = Counter()
    for (_number, subject), count in subjects.items():
        subject_totals[subject] += count
    top_subject = (
        subject_totals.most_common(1)[0][0] if subject_totals else None
    )

    return FtcImportSummary(
        rows=rows,
        imported=imported,
        skipped=rows - imported,
        unique_numbers=len(complaints),
        robocalls_added=sum(robocalls.values()),
        top_subject=top_subject,
        totals=totals,
    )


def _totals_for(connection: sqlite3.Connection) -> FtcTotals:
    row = connection.execute(
        """
        SELECT
            COUNT(*) AS numbers,
            COALESCE(SUM(complaints), 0) AS complaints,
            COALESCE(SUM(robocalls), 0) AS robocalls
        FROM ftc_numbers
        """
    ).fetchone()
    return FtcTotals(
        numbers=int(row["numbers"]),
        complaints=int(row["complaints"]),
        robocalls=int(row["robocalls"]),
    )


def ftc_totals(db_path: Optional[Path] = None) -> FtcTotals:
    path = Path(db_path) if db_path is not None else ftc_db_path()
    if not path.exists():
        return FtcTotals(numbers=0, complaints=0, robocalls=0)
    try:
        connection = _connect(path)
    except sqlite3.Error as exc:
        raise FtcImportError(f"Could not open FTC database: {exc}") from exc
    try:
        return _totals_for(connection)
    finally:
        connection.close()


def lookup_ftc(
    raw_number: str, db_path: Optional[Path] = None
) -> Optional[FtcRecord]:
    number = parse_phone(raw_number)
    e164 = e164_of(number)

    path = Path(db_path) if db_path is not None else ftc_db_path()
    if not path.exists():
        return None

    try:
        connection = _connect(path)
    except sqlite3.Error as exc:
        raise FtcImportError(f"Could not open FTC database: {exc}") from exc

    try:
        row = connection.execute(
            """
            SELECT complaints, robocalls
            FROM ftc_numbers
            WHERE number = ?
            """,
            (e164,),
        ).fetchone()
        if row is None:
            return None

        subject_row = connection.execute(
            """
            SELECT subject
            FROM ftc_subjects
            WHERE number = ?
            ORDER BY count DESC, subject ASC
            LIMIT 1
            """,
            (e164,),
        ).fetchone()

        top_subject = None
        if subject_row is not None:
            top_subject = _clean_subject(subject_row["subject"]) or None

        return FtcRecord(
            number=e164,
            complaints=int(row["complaints"]),
            robocalls=int(row["robocalls"]),
            top_subject=top_subject,
        )
    except sqlite3.Error as exc:
        raise FtcImportError(f"Could not read FTC database: {exc}") from exc
    finally:
        connection.close()


def lookup_ftc_parsed(
    number, db_path: Optional[Path] = None
) -> Optional[FtcRecord]:
    """Look up an already-parsed phonenumbers PhoneNumber."""
    return lookup_ftc(e164_of(number), db_path)
