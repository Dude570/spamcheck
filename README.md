# SpamCheck

```text
   _____ ____  ___    __  ___________  ________________ __
  / ___// __ \/   |  /  |/  / ____/ / / / ____/ ____/ //_/
  \__ \/ /_/ / /| | / /|_/ / /   / /_/ / __/ / /   / ,<
 ___/ / ____/ ___ |/ /  / / /___/ __  / /___/ /___/ /| |
/____/_/   /_/  |_/_/  /_/\____/_/ /_/_____/\____/_/ |_|
                        by Dude570
                           v1.1.0
```

SpamCheck is a local-first command-line tool for checking phone numbers
against your own spam list and FTC Do Not Call reported-calls data. It
validates numbers offline, stores everything on your machine, and shows
official reporting links. It never submits a report automatically.

Built for a phone screen and Termux, with no paid APIs, telemetry, or
runtime network calls.

## Features

- Offline phone validation with `phonenumbers`
- Country, number type, original carrier, assigned area, timezone,
  and VoIP lookup
- Personal spam list stored as a simple CSV
- Imports official FTC Do Not Call reported-calls data into SQLite
- Search across your list and FTC data with one command
- Scam tags and short notes for every save
- Repeat saves increase the count and record each date/time
- Export and import shared spam lists
- Colored `REPORTED`, `SEEN BEFORE`, and `NO REPORTS` results
- Official reporting links, including text forwarding to 7726
- Only free software: Python, `phonenumbers`, and the standard library

## Requirements

- Python 3.9 or newer
- `phonenumbers` (the only third-party dependency)
- Linux, Termux, macOS, or another Unix-like environment

## Install

### Termux

```bash
pkg update
pkg install python git
git clone https://github.com/Dude570/spamcheck.git
cd spamcheck
pip install .
spamcheck
```

### Ubuntu / Debian

```bash
sudo apt update
sudo apt install python3 python3-venv git
git clone https://github.com/Dude570/spamcheck.git
cd spamcheck
python3 -m venv .venv
source .venv/bin/activate
pip install .
spamcheck
```

If you prefer not to install the package, you can install only the
dependency and run the module from the project directory:

```bash
pip install -r requirements.txt
python3 -m spamcheck
```

On Debian or Ubuntu you can also use the packaged library:

```bash
sudo apt install python3-phonenumbers
python3 -m spamcheck
```

## Usage

Run `spamcheck` without arguments for the interactive check:

```bash
spamcheck
```

Or pass a number directly:

```bash
spamcheck "+1 202 555 0123"
```

US numbers can be entered in national format. For other countries,
include the `+` country code, for example `+44 20 7946 0958`.

### All flags

```text
spamcheck [OPTIONS] [NUMBER]

-h, --help          Show help and examples
-l, --list          Show saved spam numbers
--search NUMBER     Check your list and FTC data together
--info NUMBER       Show carrier, area, and timezone info
--import-ftc FILE   Add an FTC reported-calls CSV to ftc.db
--export FILE       Export your spam list as CSV
--import FILE       Merge a shared spam-list CSV
```

Examples:

```bash
# Interactive check and save
spamcheck

# Check a specific number without saving it
spamcheck "+1 202 555 0123"

# Help
spamcheck -h

# Show the saved list, counts, tags, notes, and dates
spamcheck -l

# Search your list and the FTC database together
spamcheck --search "+1 202 555 0123"

# Show assigned area, timezone, carrier, and VoIP flag
spamcheck --info "+1 202 555 0123"

# Import an FTC daily CSV (more files add to the totals)
spamcheck --import-ftc DNC_Complaint_Numbers_2026-12-09.csv

# Export your list to share with someone else
spamcheck --export my-shared-spam-list.csv

# Merge a shared list into your own list
spamcheck --import friend-spam-list.csv
```

## Search results

| Status | Color | Meaning |
| --- | --- | --- |
| `REPORTED` | Red | The number has at least one FTC complaint |
| `SEEN BEFORE` | Yellow | The number is only in your own spam list |
| `NO REPORTS` | Green | No FTC complaints and not in your list |

`NO REPORTS` is not proof that a number is safe. It only means the
number is absent from the local files you have imported. Caller ID can
be faked, so the number on your screen is not proof of who called.

Colors are used only when output goes to a terminal. Set `NO_COLOR=1`
to disable them.

## Number info

`spamcheck --info NUMBER` prints the offline metadata for a number:

```text
NUMBER INFO
Number: +1 202-555-0123
National: (202) 555-0123
E.164: +12025550123
Country: United States (US)
Area: Washington D.C.
Type: Fixed line or mobile
VoIP: no
Original carrier: Unknown
Timezones: America/New_York
Your list: not saved
```

`Area` is the region the number was assigned to, and `Timezones` are
the zones for that range. Neither is the current location of a phone.
SpamCheck cannot track a device: real-time location requires the
carrier and legal process, not a number lookup. Toll-free and other
non-geographic numbers can cover many areas and timezones.

## Your spam list

Each save is stored in `~/spamcheck/my-spam-list.csv` with this schema:

```text
number,tag,note,timestamp
```

Saving the same number again adds another row. SpamCheck derives the
total count, first and last dates, tags, and note from those rows, so
the history is never overwritten.

Available tags:

- `car warranty`
- `IRS or tax`
- `fake bank`
- `tech support`
- `prize or lottery`
- `utility`
- `other`

Notes are optional and limited to 200 characters. New list files are
created with owner-only permissions, and the file is ignored by Git.

## FTC data

Download the official daily CSV files from the FTC's Do Not Call data
page:

<https://www.ftc.gov/policy-notices/open-government/data-sets/do-not-call-data>

The page lists files named like `DNC_Complaint_Numbers_YYYY-MM-DD.csv`.
The FTC updates the data on weekdays. There is also an API endpoint:

<https://www.ftc.gov/developer/api/v0/endpoints/do-not-call-dnc-reported-calls-data-api>

Import a downloaded file with:

```bash
spamcheck --import-ftc DNC_Complaint_Numbers_2026-12-09.csv
```

The importer:

- Finds the phone column automatically (any header containing `phone`)
- Detects the subject and robocall columns when present
- Stores valid numbers in `~/spamcheck/ftc.db`
- Adds complaint, subject, and robocall counts to existing totals
- Shows rows read, valid complaints, skipped rows, unique numbers,
  the most common subject, robocall reports, and database totals

Import each daily file once. Importing the same file again will add its
complaints to the totals again.

The FTC says this data is reported by consumers and is not verified.
A complaint does not prove wrongdoing, and scammers can spoof numbers.

## Report manually

SpamCheck does not file complaints for you. Use the official pages:

- Fraud: <https://reportfraud.ftc.gov>
- Do Not Call: <https://www.donotcall.gov>
- FCC complaints: <https://consumercomplaints.fcc.gov>
- Forward scam texts to `7726` (SPAM)

## Data and privacy

SpamCheck keeps two local files:

```text
~/spamcheck/my-spam-list.csv   Your saves, tags, notes, and timestamps
~/spamcheck/ftc.db             Imported FTC counts and subjects
```

Both paths are listed in `.gitignore` so personal data is not committed.
Local data files are created with owner-only permissions (`0600`), and a
data directory created by SpamCheck uses `0700`. Exported lists use the
same CSV schema and can contain notes, so review a file before sharing
it.

At runtime, SpamCheck does not make network requests. Downloading FTC
files and installing dependencies are separate, manual actions.

## Security

- Notes and FTC subjects are stripped of terminal escape sequences and
  control characters before they are stored or displayed.
- Notes that start with `=`, `+`, `-`, `@`, or `'` get a leading
  apostrophe in the list and in exports. Spreadsheets then treat them as
  text instead of formulas. SpamCheck removes the extra apostrophe when
  it reads a list back.
- Imported CSV files must be regular files no larger than 50 MB and no
  more than 200,000 rows.
- Malformed UTF-8, broken CSV fields, and unsupported file types produce
  an error instead of a traceback.

## Notes and limitations

- Carrier data is the original assignment and may be stale after a
  number is ported.
- `Area` and `Timezones` come from the number's assigned range; they do
  not show where the phone currently is.
- `phonenumbers` metadata is offline and can lag behind number changes.
- FTC complaint counts reflect unverified consumer reports.
- This tool does not block calls and is not legal advice.
- Only US numbers are assumed when you leave off a country code.

## Tests

The test suite uses only the standard library's `unittest`:

```bash
python3 -m unittest discover -s tests -v
```

It covers phone parsing, saves and repeat counts, tags and notes,
CSV import/export, FTC imports and additive totals, SQLite lookups,
search statuses, CLI flags, banner width, and colors.

## License

MIT License. See [LICENSE](LICENSE).

Copyright (c) 2026 Dude570
