"""Terminal views for saved logs."""

import shutil
from collections.abc import Iterable

from colorama import Fore
from sqlcipher3 import Connection
from wcwidth import wrap

from . import log_store
from .dates import parse_lookback
from .display import LIST_INDENT, color, message
from .edit_input import EditCancelled, read_text
from .log_store import LogRow

COMMANDS = {"-vf": "feedback", "-va": "achievement", "-vp": "protocol", "-vd": "diary"}


def print_entry(stamp: str, text: str) -> None:
    """Wrap text under its first line while keeping the date visible.

    Parameters
    ----------
    stamp : str
        Local date or timestamp.
    text : str
        Text to display.
    """
    columns = shutil.get_terminal_size().columns
    prefix = LIST_INDENT + color(stamp, Fore.CYAN) + "    "
    indent = " " * (len(LIST_INDENT) + len(stamp) + 4)
    if columns - len(indent) < 8:
        print(prefix.rstrip())
        prefix = indent = LIST_INDENT
    width = max(1, columns - len(indent))
    for line in text.split("\n"):
        for part in wrap(line.expandtabs(4), width=width) or [""]:
            print((prefix + part).rstrip())
            prefix = indent


def advance() -> bool:
    """Wait for Enter and stop browsing on Escape.

    Returns
    -------
    bool
        False when the user leaves the viewer.
    """
    try:
        return read_text("") != "\x1b"
    except EditCancelled:
        return False


def display_entries(rows: Iterable[LogRow], *, paged: bool = False) -> None:
    """Print matching rows, optionally waiting between entries.

    Parameters
    ----------
    rows : Iterable[LogRow]
        Newest-first pairs of local timestamps and text.
    paged : bool
        Wait for Enter between entries.
    """
    first = True
    for stamp, text in rows:
        if not first and paged and not advance():
            print()
            return
        if first or paged:
            print()
        print_entry(stamp, text)
        print()
        first = False
    if first:
        message("No matching entries.")


def show(db: Connection, command: str, args: str) -> None:
    """Display a log selection, paging longer entry types.

    Parameters
    ----------
    db : Connection
        Open database connection.
    command : str
        Command including any flags.
    args : str
        Arguments after the command.
    """
    mode = COMMANDS[command]
    tokens = args.split(" ") if mode == "feedback" else args.split()
    filters, days = parse_lookback(tokens)
    rows = log_store.select_entries(db, mode, filters, days)
    display_entries(rows, paged=mode in ("protocol", "diary"))
