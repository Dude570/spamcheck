"""Small terminal UI helpers. No third-party dependencies."""

from __future__ import annotations

import os
import sys
import textwrap
from typing import Iterable, Optional, TextIO

from . import __author__, __version__
from .security import clean_text

WIDTH = 58

BANNER_WIDTH = 58

BANNER_LINES = (
    r"   _____ ____  ___    __  ___________  ________________ __",
    r"  / ___// __ \/   |  /  |/  / ____/ / / / ____/ ____/ //_/",
    r"  \__ \/ /_/ / /| | / /|_/ / /   / /_/ / __/ / /   / ,<",
    r" ___/ / ____/ ___ |/ /  / / /___/ __  / /___/ /___/ /| |",
    r"/____/_/   /_/  |_/_/  /_/\____/_/ /_/_____/\____/_/ |_|",
)

COLORS = {
    "red": "\033[1;31m",
    "green": "\033[1;32m",
    "yellow": "\033[1;33m",
    "cyan": "\033[1;36m",
    "dim": "\033[2m",
}
RESET = "\033[0m"


def _stream(stream: Optional[TextIO]) -> TextIO:
    return stream if stream is not None else sys.stdout


def color_enabled(stream: Optional[TextIO] = None) -> bool:
    target = _stream(stream)
    return bool(
        getattr(target, "isatty", lambda: False)()
        and not os.environ.get("NO_COLOR")
    )


def style(text: str, color: Optional[str], stream: Optional[TextIO] = None) -> str:
    if not color or not color_enabled(stream):
        return text
    return f"{COLORS[color]}{text}{RESET}"


def emit(
    text: str = "",
    *,
    stream: Optional[TextIO] = None,
    color: Optional[str] = None,
) -> None:
    target = _stream(stream)
    print(style(text, color, target), file=target)


def field(
    label: str,
    value: str,
    *,
    stream: Optional[TextIO] = None,
    color: Optional[str] = None,
) -> None:
    """Print a wrapped label/value pair that fits a phone screen."""
    text = f"{label}: {clean_text(value)}"
    for line in textwrap.wrap(
        text, width=WIDTH, subsequent_indent="  ", break_long_words=True
    ) or [text]:
        emit(line, stream=stream, color=color)


def wrapped(
    text: str,
    *,
    stream: Optional[TextIO] = None,
    color: Optional[str] = None,
    indent: str = "",
) -> None:
    for line in textwrap.wrap(
        text,
        width=WIDTH,
        subsequent_indent=indent,
        break_long_words=True,
    ) or [text]:
        emit(line, stream=stream, color=color)


def print_banner(stream: Optional[TextIO] = None) -> None:
    """Print the cyan banner with a yellow byline and version."""
    target = _stream(stream if stream is not None else sys.stderr)

    emit("", stream=target)
    for line in BANNER_LINES:
        emit(line, stream=target, color="cyan")
    emit(f"by {__author__}".center(BANNER_WIDTH), stream=target, color="yellow")
    emit(f"v{__version__}".center(BANNER_WIDTH), stream=target, color="yellow")
    emit("", stream=target)


def print_caller_id_warning(stream: Optional[TextIO] = None) -> None:
    wrapped(
        "Note: caller ID can be faked. A displayed number is not proof "
        "of who called.",
        stream=stream,
        color="yellow",
    )


def print_report_links(stream: Optional[TextIO] = None) -> None:
    emit(
        "Report manually (nothing is submitted automatically):",
        stream=stream,
        color="cyan",
    )
    emit("  https://reportfraud.ftc.gov", stream=stream)
    emit("  https://www.donotcall.gov", stream=stream)
    emit("  https://consumercomplaints.fcc.gov", stream=stream)
    emit("  Forward scam texts to 7726", stream=stream)


def print_unverified_note(stream: Optional[TextIO] = None) -> None:
    wrapped(
        "FTC data is unverified consumer reports. A report does not prove "
        "wrongdoing; scammers can spoof caller ID.",
        stream=stream,
        color="yellow",
    )


def print_metadata_note(stream: Optional[TextIO] = None) -> None:
    wrapped(
        "Area and timezone describe the number's assigned range, not "
        "the device's current location. SpamCheck cannot track a phone.",
        stream=stream,
        color="dim",
    )


def status_text(status: str) -> str:
    colors = {
        "REPORTED": "red",
        "SEEN BEFORE": "yellow",
        "NO REPORTS": "green",
    }
    return style(status, colors.get(status), sys.stdout)


def banner_width_ok(lines: Iterable[str] = BANNER_LINES) -> bool:
    return all(len(line) < 60 for line in lines)
