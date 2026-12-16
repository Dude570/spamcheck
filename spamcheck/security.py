"""Input cleanup, spreadsheet-safe CSV cells, and private file modes."""

from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path
from typing import Optional

# Refuse very large or very long inputs before they can exhaust memory.
MAX_CSV_BYTES = 50 * 1024 * 1024
MAX_CSV_ROWS = 200_000

# ANSI CSI/OSC sequences and simple two-byte escapes.
_ANSI_ESCAPE_RE = re.compile(
    r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\)|[@-Z\\-_])"
)

# Excel and LibreOffice treat cells starting with these characters as
# formulas. A leading apostrophe keeps the cell as text.
_FORMULA_PREFIXES = ("=", "+", "-", "@", "'", "\t", "\r")


def clean_text(value: object, limit: Optional[int] = None) -> str:
    """Strip terminal escapes and control characters, then tidy spacing."""
    text = _ANSI_ESCAPE_RE.sub("", str(value or ""))
    text = "".join(
        char
        for char in text
        if char.isspace()
        or unicodedata.category(char) not in {"Cc", "Cf"}
    )
    text = " ".join(text.split())
    if limit is not None:
        text = text[:limit]
    return text


def escape_csv_cell(value: object) -> str:
    """Prefix a cell so a spreadsheet does not evaluate it as a formula."""
    text = str(value or "")
    if text.startswith(_FORMULA_PREFIXES):
        return "'" + text
    return text


def unescape_csv_cell(value: object) -> str:
    """Undo escape_csv_cell for cells written by SpamCheck."""
    text = str(value or "")
    if len(text) >= 2 and text[0] == "'" and text[1] in _FORMULA_PREFIXES:
        return text[1:]
    return text


def ensure_private_file(path: Path) -> None:
    """Best-effort owner-only permissions for a data file."""
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def ensure_private_dir(path: Path) -> None:
    """Create a data directory with owner-only permissions when new."""
    created = not path.exists()
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if created:
        try:
            os.chmod(path, 0o700)
        except OSError:
            pass
