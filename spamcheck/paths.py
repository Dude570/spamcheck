"""Filesystem paths for SpamCheck's local data.

The default location is ~/spamcheck, as documented. SPAMCHECK_HOME is an
optional override used by the test suite so tests never touch real data.
"""

from __future__ import annotations

import os
from pathlib import Path


def data_dir() -> Path:
    override = os.environ.get("SPAMCHECK_HOME")
    if override:
        return Path(override).expanduser()
    return Path.home() / "spamcheck"


def spam_csv_path() -> Path:
    return data_dir() / "my-spam-list.csv"


def ftc_db_path() -> Path:
    return data_dir() / "ftc.db"
