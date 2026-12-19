"""Markdown exports of locally dated log entries."""

import re
import shlex
from collections.abc import Callable, Iterable, Sequence
from datetime import date
from itertools import groupby
from pathlib import Path
from tempfile import NamedTemporaryFile

from sqlcipher3 import Connection

from .log_store import LogRow, select_entries

MONTHS = (
    "Januar",
    "Februar",
    "März",
    "April",
    "Mai",
    "Juni",
    "Juli",
    "August",
    "September",
    "Oktober",
    "November",
    "Dezember",
)


def render(mode: str, rows: Iterable[LogRow]) -> str:
    """Format newest-first rows as timestamp sections or monthly lists.

    Parameters
    ----------
    mode : str
        Log category.
    rows : Iterable[LogRow]
        Newest-first pairs of local timestamps and text.

    Returns
    -------
    str
        Markdown ready for writing.
    """
    if mode in ("diary", "protocol"):
        return "\n\n".join(f"### {stamp}\n\n{text}" for stamp, text in rows) + "\n"

    sections = []
    for month, entries in groupby(rows, key=lambda row: row[0][:7]):
        year, number = month.split("-")
        heading = f"### {MONTHS[int(number) - 1]} {year}"
        bullets = ["- " + text.replace("\n", "\n  ") for _, text in entries]
        sections.append(heading + "\n\n" + "\n".join(bullets))
    return "\n\n".join(sections) + "\n"


def parse_args(line: str) -> tuple[str, list[str], int | None]:
    """Parse a mode, quoted filters and an optional day limit.

    Parameters
    ----------
    line : str
        Arguments after the export command.

    Returns
    -------
    tuple[str, list[str], int | None]
        Mode, filters and optional number of calendar days.
    """
    lexer = shlex.shlex(line, posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    lexer.escape = ""
    tokens = list(lexer)
    if not tokens:
        raise ValueError("Use -export MODE [filters].")
    mode = tokens.pop(0).casefold()
    days = None
    filters = []
    for arg in tokens:
        if arg.startswith("--"):
            if days is not None or not re.fullmatch(r"--[0-9]+", arg):
                raise ValueError("Provide one lookback in days, e.g. --7.")
            days = int(arg[2:])
            if days == 0:
                raise ValueError("Use a positive number of days.")
        else:
            filters.append(arg)
    return mode, filters, days


def export_path(mode: str, filters: Sequence[str]) -> Path:
    """Build the home-directory filename from validated filters.

    Parameters
    ----------
    mode : str
        Log category.
    filters : Sequence[str]
        Validated recipient or metadata tokens.

    Returns
    -------
    Path
        Markdown destination in the home directory.
    """
    if mode == "feedback":
        suffix = re.sub(r"[^\w-]+", "_", " ".join(filters).strip())
    elif mode == "protocol":
        suffix = filters[0][1:].casefold()
    elif mode == "diary":
        suffix = "_".join(dict.fromkeys(item.casefold() for item in filters))
    else:
        suffix = ""
    return Path.home() / f"autoexport_{mode}_{suffix or 'all'}.md"


def export(
    db: Connection, line: str, *, confirm_replace: Callable[[Path], bool] | None = None
) -> tuple[Path, int]:
    """Write matching log entries to a UTF-8 Markdown file.

    Parameters
    ----------
    db : Connection
        Open Doeclog database.
    line : str
        Arguments following the export command.
    confirm_replace : callable, optional
        Approve replacing a given path. Without it, existing files are kept.

    Returns
    -------
    tuple[Path, int]
        Output path and number of exported entries.
    """
    mode, filters, days = parse_args(line)
    rows = select_entries(db, mode, filters)
    if days is not None:
        today = date.today()
        rows = (row for row in rows if 0 <= (today - date.fromisoformat(row[0][:10])).days < days)
    entries = list(rows)
    if not entries:
        raise ValueError("No matching entries to export.")
    content = render(mode, entries)
    path = export_path(mode, filters)
    if (path.exists() or path.is_symlink()) and not (confirm_replace and confirm_replace(path)):
        raise ValueError("Export cancelled. Existing file unchanged.")
    with NamedTemporaryFile(
        dir=path.parent, mode="w", encoding="utf-8", delete_on_close=False
    ) as output:
        output.write(content)
        output.close()
        Path(output.name).replace(path)
    return path, len(entries)
