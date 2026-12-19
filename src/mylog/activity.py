"""Chronological overview of saved todo and log events."""

import shutil

from colorama import Fore
from sqlcipher3 import Connection
from wcwidth import clip, ljust, width

from .dates import parse_lookback
from .display import LIST_INDENT, color, message

ACTION_COLORS = {
    1: Fore.LIGHTBLUE_EX,  # Open todo
    2: Fore.GREEN,  # Close todo
    3: Fore.LIGHTMAGENTA_EX,  # Feedback
    4: Fore.YELLOW,  # Protocol
    5: Fore.LIGHTCYAN_EX,  # Diary
    6: Fore.LIGHTGREEN_EX,  # Achievement
}

EVENTS = """
    WITH events(stamp, kind, id, action, preview) AS (
        SELECT open_time, 1, id, 'Open a todo', text FROM tasks
        UNION ALL
        SELECT close_time, 2, id, 'Close a todo', text FROM tasks WHERE close_time IS NOT NULL
        UNION ALL
        SELECT created_at, 3, id, 'Log feedback for ' || recipient, NULL FROM feedback
        UNION ALL
        SELECT p.created_at, 4, p.id, 'Log protocol for project @' || coalesce(g.name, 'none'), NULL
        FROM protocols p LEFT JOIN projects g ON g.id = p.project_id
        UNION ALL
        SELECT created_at, 5, id, 'Log diary entry', text FROM diary
        UNION ALL
        SELECT created_at, 6, id, 'Log achievement', text FROM achievements
    )
    SELECT datetime(stamp, 'localtime'), kind, action, preview FROM events
    WHERE :days IS NULL OR julianday(date('now', 'localtime'))
        - julianday(date(stamp, 'localtime')) BETWEEN 0 AND :days - 1
    ORDER BY stamp DESC, kind DESC, id DESC
"""


def _shorten(text: str, space: int) -> str:
    """Fit a single line to the available terminal cells."""
    text = " ".join(text.split())
    if space <= 0:
        return ""
    if width(text) <= space:
        return text
    return clip(text, end=space - 1).rstrip() + "…"


def show(db: Connection, args: str) -> None:
    """Show newest events first, optionally limited to the last N local days."""
    filters, days = parse_lookback(args.split())
    if filters:
        raise ValueError("Use -a [--N], e.g. -a --20.")
    columns = shutil.get_terminal_size().columns
    rows = db.execute(EVENTS, {"days": days}).fetchall()
    if not rows:
        message("No matching activities.")
        return

    indent = LIST_INDENT if columns >= 80 else "  "
    space = columns - len(indent) - len(rows[0][0]) - 2
    stack_stamp = space < 25
    if stack_stamp:
        space = columns - len(indent)
    # Reserve two spaces and at least eight cells for the preview.
    longest = max(width(action) for _, _, action, _ in rows)
    action_width = min(longest, max(15, space - 10))
    preview_width = space - action_width - 2

    print()
    for stamp, kind, action, preview in rows:
        prefix = indent + color(stamp, Fore.CYAN) + "  "
        if stack_stamp:
            print(prefix.rstrip())
            prefix = indent
        label = _shorten(action, action_width)
        if preview is None:
            print(prefix + color(label, ACTION_COLORS[kind]))
        else:
            title = color(ljust(label, action_width), ACTION_COLORS[kind])
            print(prefix + title + "  " + _shorten(preview, preview_width))
    print()
