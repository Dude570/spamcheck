"""Command-line interface for SpamCheck."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List, Optional

from . import __version__, ui
from .ftc import (
    FtcImportError,
    import_ftc_csv,
    lookup_ftc_parsed,
)
from .phone import (
    PhoneError,
    describe_phone,
    format_timezones,
    parse_phone,
)
from .security import clean_text
from .spam_store import (
    TAGS,
    SpamListError,
    SpamSummary,
    aggregate,
    append_event,
    export_shared_csv,
    format_timestamp,
    import_shared_csv,
    load_summaries,
    read_events,
)


class SpamHelpFormatter(argparse.RawDescriptionHelpFormatter):
    def __init__(self, prog: str):
        super().__init__(prog, width=59, max_help_position=24)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="spamcheck",
        usage="spamcheck [OPTIONS] [NUMBER]",
        description=(
            f"SpamCheck v{__version__} - local-first phone spam lookup.\n"
            "Looks up your list and FTC data offline. Reports are never\n"
            "submitted automatically."
        ),
        epilog=(
            "Examples:\n"
            "  spamcheck\n"
            '  spamcheck "+1 202 555 0123"\n'
            "  spamcheck -l\n"
            '  spamcheck --search "+1 202 555 0123"\n'
            '  spamcheck --info "+1 202 555 0123"\n'
            "  spamcheck --import-ftc DNC_FILE.csv\n"
            "  spamcheck --export shared-spam.csv\n"
            "  spamcheck --import shared-spam.csv\n"
            "\n"
            "Nothing is submitted automatically. Report manually:\n"
            "  https://reportfraud.ftc.gov\n"
            "  https://www.donotcall.gov\n"
            "  https://consumercomplaints.fcc.gov\n"
            "  Forward scam texts to 7726.\n"
        ),
        formatter_class=SpamHelpFormatter,
        allow_abbrev=False,
    )

    actions = parser.add_mutually_exclusive_group()
    actions.add_argument(
        "-l",
        "--list",
        action="store_true",
        help="Show saved spam numbers",
    )
    actions.add_argument(
        "--search",
        metavar="NUMBER",
        help="Check your list and FTC data together",
    )
    actions.add_argument(
        "--info",
        metavar="NUMBER",
        help="Show carrier, area, and timezone info",
    )
    actions.add_argument(
        "--import-ftc",
        metavar="FILE",
        help="Add an FTC reported-calls CSV to ftc.db",
    )
    actions.add_argument(
        "--export",
        metavar="FILE",
        help="Export your spam list as CSV",
    )
    actions.add_argument(
        "--import",
        dest="import_file",
        metavar="FILE",
        help="Merge a shared spam-list CSV",
    )
    parser.add_argument(
        "number",
        nargs="?",
        help="Phone number to check; prompts if omitted",
    )
    return parser


def _plural(count: int, singular: str, plural: Optional[str] = None) -> str:
    if count == 1:
        return singular
    return plural if plural is not None else singular + "s"


def _format_tags(summary: SpamSummary) -> str:
    ordered = sorted(
        summary.tags.items(), key=lambda item: (-item[1], item[0])
    )
    return ", ".join(f"{tag} ({count})" for tag, count in ordered) or "none"


def _error(message: str) -> None:
    ui.emit(f"Error: {clean_text(message)}", stream=sys.stderr, color="red")


def _read_input(prompt: str) -> Optional[str]:
    try:
        return input(prompt)
    except EOFError:
        ui.emit("")
        return None


def cmd_list() -> int:
    events = read_events()
    summaries = aggregate(events)
    if not summaries:
        ui.emit("Your spam list is empty.")
        ui.emit("Run spamcheck with a number to add one.")
        return 0

    total = sum(summary.count for summary in summaries.values())
    ordered = sorted(
        summaries.values(), key=lambda summary: summary.last_seen, reverse=True
    )

    ui.emit(ui.style("SAVED SPAM NUMBERS", "cyan"))
    ui.emit(
        f"{len(ordered)} {_plural(len(ordered), 'number')} / "
        f"{total} {_plural(total, 'save')}"
    )

    for summary in ordered:
        info = describe_phone(parse_phone(summary.number))
        ui.emit("")
        ui.emit(
            ui.style(info.international, "cyan")
            + f"  {summary.count} {_plural(summary.count, 'save')}"
        )
        ui.field("Last", format_timestamp(summary.last_seen))

        shown = summary.timestamps[-5:]
        dates = ", ".join(format_timestamp(value) for value in shown)
        if len(summary.timestamps) > len(shown):
            earlier = len(summary.timestamps) - len(shown)
            dates += f" (+{earlier} earlier)"
        ui.field("Dates", dates)
        ui.field("Tags", _format_tags(summary))
        if summary.latest_note:
            ui.field("Note", summary.latest_note)

    return 0


def cmd_search(raw_number: str) -> int:
    number = parse_phone(raw_number)
    info = describe_phone(number)
    local = load_summaries().get(info.e164)
    ftc = lookup_ftc_parsed(number)

    if ftc is not None and ftc.complaints > 0:
        status = "REPORTED"
    elif local is not None:
        status = "SEEN BEFORE"
    else:
        status = "NO REPORTS"

    ui.emit(ui.style("SEARCH", "cyan"))
    ui.field("Number", info.international)
    ui.field("Country", f"{info.country} ({info.region})")
    ui.field("Area", info.area)
    ui.field("Type", info.number_type)
    ui.emit("")
    ui.emit(f"Status: {ui.status_text(status)}")
    ui.emit("")

    if local is not None:
        ui.field(
            "Your list",
            f"{local.count} {_plural(local.count, 'save')}",
        )
        ui.field("Last saved", format_timestamp(local.last_seen))
        ui.field("Tags", _format_tags(local))
        if local.latest_note:
            ui.field("Note", local.latest_note)
    else:
        ui.field("Your list", "not saved")

    if ftc is not None:
        ui.field("FTC complaints", f"{ftc.complaints:,}")
        ui.field("Robocall reports", f"{ftc.robocalls:,}")
        ui.field("Top subject", ftc.top_subject or "not recorded")
    else:
        ui.field("FTC complaints", "0 (no imported report)")

    ui.print_unverified_note()
    ui.print_caller_id_warning()
    ui.emit("")
    ui.print_report_links()
    return 0


def cmd_info(raw_number: str) -> int:
    number = parse_phone(raw_number)
    info = describe_phone(number)

    ui.emit(ui.style("NUMBER INFO", "cyan"))
    ui.field("Number", info.international)
    ui.field("National", info.national)
    ui.field("E.164", info.e164)
    ui.field("Country", f"{info.country} ({info.region})")
    ui.field("Area", info.area)
    ui.field("Type", info.number_type)
    ui.field("VoIP", "yes" if info.is_voip else "no")
    ui.field("Original carrier", info.carrier)
    ui.field("Timezones", format_timezones(info.timezones))

    local = load_summaries().get(info.e164)
    if local is not None:
        ui.field(
            "Your list",
            f"{local.count} {_plural(local.count, 'save')}",
        )
    else:
        ui.field("Your list", "not saved")

    ui.emit("")
    ui.print_metadata_note()
    ui.wrapped(
        "Carrier data is the original assignment and may be stale after "
        "porting.",
        color="dim",
    )
    return 0


def cmd_import_ftc(filename: str) -> int:
    source = Path(filename).expanduser()
    summary = import_ftc_csv(source)

    ui.emit(ui.style("FTC IMPORT", "cyan"))
    ui.field("File", str(source))
    ui.field("Rows read", f"{summary.rows:,}")
    ui.field("Valid complaints", f"{summary.imported:,}")
    ui.field("Skipped", f"{summary.skipped:,} invalid/missing phone")
    ui.field("Numbers in file", f"{summary.unique_numbers:,}")
    ui.field("Robocall reports", f"{summary.robocalls_added:,} added")
    ui.field("Top subject", summary.top_subject or "not recorded")
    ui.field(
        "FTC totals",
        f"{summary.totals.complaints:,} complaints / "
        f"{summary.totals.numbers:,} numbers",
    )
    ui.field("Robocall total", f"{summary.totals.robocalls:,}")
    ui.emit("More FTC files add to these totals.")
    ui.print_unverified_note()
    return 0


def cmd_export(filename: str) -> int:
    destination = Path(filename).expanduser()
    count, numbers = export_shared_csv(destination)

    ui.emit(ui.style("EXPORT", "cyan"))
    ui.field("Events", f"{count:,}")
    ui.field("Numbers", f"{numbers:,}")
    ui.field("File", str(destination))
    if count == 0:
        ui.emit("Your list was empty; only the CSV header was written.")
    return 0


def cmd_import(filename: str) -> int:
    source = Path(filename).expanduser()
    stats = import_shared_csv(source)
    summaries = load_summaries()
    total_events = sum(summary.count for summary in summaries.values())

    ui.emit(ui.style("IMPORT", "cyan"))
    ui.field("File", str(source))
    ui.field("New events", f"{stats.imported:,}")
    ui.field("Numbers in import", f"{stats.numbers:,}")
    ui.field("Duplicates skipped", f"{stats.duplicates:,}")
    ui.field("Invalid rows", f"{stats.invalid:,}")
    if stats.tag_fallbacks:
        ui.field("Tags defaulted to other", f"{stats.tag_fallbacks:,}")
    if stats.timestamp_fallbacks:
        ui.field(
            "Timestamps defaulted to now",
            f"{stats.timestamp_fallbacks:,}",
        )
    ui.field(
        "Your list",
        f"{total_events:,} events / {len(summaries):,} numbers",
    )
    if stats.imported == 0:
        ui.emit("No new events were imported.")
    return 0


def _choose_tag() -> str:
    ui.emit("Scam tag:")
    for index, tag in enumerate(TAGS, start=1):
        ui.emit(f"  {index}) {tag}")

    default = len(TAGS)
    while True:
        raw = _read_input(f"Choose 1-{len(TAGS)} [default {default}]: ")
        if raw is None:
            return TAGS[default - 1]
        raw = raw.strip()
        if not raw:
            return TAGS[default - 1]
        if raw.isdigit() and 1 <= int(raw) <= len(TAGS):
            return TAGS[int(raw) - 1]
        ui.emit(
            f"Enter a number from 1 to {len(TAGS)}.",
            stream=sys.stderr,
            color="yellow",
        )


def cmd_interactive(number_arg: Optional[str] = None) -> int:
    if number_arg:
        number = parse_phone(number_arg)
    else:
        while True:
            raw = _read_input("Phone number (Ctrl+C to quit): ")
            if raw is None:
                ui.emit("No input received.", stream=sys.stderr, color="yellow")
                return 0
            raw = raw.strip()
            if not raw:
                ui.emit("No number entered.")
                return 0
            try:
                number = parse_phone(raw)
                break
            except PhoneError as exc:
                _error(str(exc))

    info = describe_phone(number)
    local = load_summaries().get(info.e164)

    ui.emit(ui.style("PHONE CHECK", "cyan"))
    ui.field("Number", info.international)
    ui.field("Country", f"{info.country} ({info.region})")
    ui.field("Area", info.area)
    ui.field("Type", info.number_type)
    ui.field("VoIP", "yes" if info.is_voip else "no")
    ui.field("Original carrier", info.carrier)
    ui.field("Timezones", format_timezones(info.timezones))
    if local is not None:
        ui.field(
            "Your list",
            f"{local.count} {_plural(local.count, 'save')}",
        )
    ui.print_caller_id_warning()
    ui.wrapped(
        "Carrier data is the original assignment and may be stale after "
        "porting.",
        color="dim",
    )
    ui.emit("")

    answer = _read_input("Save to your spam list? [y/N]: ")
    if answer is None:
        ui.emit("Nothing saved.")
        ui.emit("")
        ui.print_report_links()
        return 0

    if answer.strip().casefold() not in {"y", "yes"}:
        ui.emit("Not saved.")
        ui.emit("")
        ui.print_report_links()
        return 0

    tag = _choose_tag()
    note_raw = _read_input("Short note (optional): ")
    note = "" if note_raw is None else note_raw
    if len(" ".join(note.split())) > 200:
        ui.emit(
            "Note shortened to 200 characters.",
            stream=sys.stderr,
            color="yellow",
        )

    event = append_event(info.e164, tag=tag, note=note)
    summary = load_summaries().get(info.e164)
    count = summary.count if summary else 1

    if count > 1:
        ui.emit(
            f"Saved again. Call count: {count}.",
            stream=sys.stdout,
            color="green",
        )
    else:
        ui.emit("Saved to your spam list.", color="green")
    ui.field("Tag", tag)
    ui.field("When", format_timestamp(event.timestamp))
    if event.note:
        ui.field("Note", event.note)
    ui.emit("")
    ui.print_report_links()
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ui.print_banner()

    parser = build_parser()
    args = parser.parse_args(argv)

    if args.number and any(
        [
            args.list,
            args.search,
            args.info,
            args.import_ftc,
            args.export,
            args.import_file,
        ]
    ):
        parser.error("NUMBER cannot be combined with an action flag.")

    try:
        if args.list:
            return cmd_list()
        if args.search:
            return cmd_search(args.search)
        if args.info:
            return cmd_info(args.info)
        if args.import_ftc:
            return cmd_import_ftc(args.import_ftc)
        if args.export:
            return cmd_export(args.export)
        if args.import_file:
            return cmd_import(args.import_file)
        return cmd_interactive(args.number)
    except KeyboardInterrupt:
        ui.emit("")
        ui.emit("Cancelled.", stream=sys.stderr, color="yellow")
        return 130
    except (PhoneError, SpamListError, FtcImportError, OSError) as exc:
        _error(str(exc))
        return 1
