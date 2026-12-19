"""Format todo lists, status messages and completion summaries."""

import os
import sys
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Self

from colorama import Fore
from prompt_toolkit.utils import get_cwidth
from sqlcipher3 import Connection

from . import storage
from .dates import parse_lookback, summary_cutoff, time_parts
from .task import Task, parse

LIST_INDENT = "    "
TITLE_LIMIT = 28


@dataclass(frozen=True)
class ListMode:
    """Describe which todos to show and how to order them.

    Attributes
    ----------
    done : bool or None
        False selects open todos, True closed todos and None both.
    verbose : bool
        Include metadata and timing columns.
    sort_tasks : bool
        Order each group by deadline and priority.
    """

    done: bool | None = False
    verbose: bool = False
    sort_tasks: bool = False

    @classmethod
    def from_command(cls, command: str) -> Self:
        """Parse unordered list flags and reject conflicting scopes.

        Parameters
        ----------
        command : str
            Command including any flags.

        Returns
        -------
        Self
            Validated selection and formatting options.
        """
        flags = set(command[2:])
        if not command.startswith("-s") or flags - set("acsv"):
            raise ValueError(f"Invalid show command: {command}. Use -s with a, c, s or v.")
        if {"a", "c"} <= flags:
            raise ValueError("Choose either a (all) or c (closed), not both.")
        return cls(
            done=None if "a" in flags else "c" in flags,
            verbose="v" in flags,
            sort_tasks="s" in flags,
        )


def message(*parts: object) -> None:
    """Print one status message surrounded by blank lines.

    Parameters
    ----------
    *parts : object
        Values separated by spaces.
    """
    print()
    print(*parts)
    print()


def color(text: str, shade: str) -> str:
    """Apply an ANSI foreground color when the terminal allows it.

    Parameters
    ----------
    text : str
        Text to display.
    shade : str
        ANSI foreground escape sequence.

    Returns
    -------
    str
        Styled text or the original text when colors are disabled.
    """
    if not sys.stdout.isatty() or os.getenv("NO_COLOR"):
        return text
    return f"{shade}{text}{Fore.RESET}"


def tag_color(text: str) -> str:
    """Style a tag or group of tags.

    Parameters
    ----------
    text : str
        Text to display.

    Returns
    -------
    str
        Tag text in the configured color.
    """
    return color(text, Fore.MAGENTA)


def project_color(text: str) -> str:
    """Highlight the unassigned project separately.

    Parameters
    ----------
    text : str
        Text to display.

    Returns
    -------
    str
        Project text with the unassigned group highlighted.
    """
    return color(text, Fore.YELLOW if text == "@none" else Fore.CYAN)


def priority_shade(priority: int | None) -> str:
    """Choose a muted color for unprioritized todos.

    Parameters
    ----------
    priority : int | None
        Priority level from zero to three.

    Returns
    -------
    str
        Foreground sequence for the priority.
    """
    return Fore.LIGHTBLACK_EX if priority == 0 else Fore.YELLOW


def priority_color(priority: int | None) -> str:
    """Format a priority with its command prefix.

    Parameters
    ----------
    priority : int | None
        Priority level from zero to three.

    Returns
    -------
    str
        Priority token with its foreground color.
    """
    return color(f"!{priority}", priority_shade(priority))


def label(task: Task, *, styled: bool = False) -> str:
    """Format an unabridged title and its assigned metadata.

    Parameters
    ----------
    task : Task
        Todo to process.
    styled : bool
        Apply terminal colors when supported.

    Returns
    -------
    str
        Title with the assigned metadata.
    """
    if not styled:
        return f"{task.text} {task.metadata()}".rstrip()
    parts = [color(task.text, Fore.LIGHTBLUE_EX)]
    if task.project:
        parts.append(project_color(task.project_label))
    parts.extend(tag_color(tag) for tag in task.tag_labels)
    if task.priority:
        parts.append(priority_color(task.priority))
    return " ".join(parts)


def aligned_times(tasks: Sequence[Task], today: date) -> list[str]:
    """Right-align each calendar unit across the visible rows.

    Parameters
    ----------
    tasks : Sequence[Task]
        Todos in display order.
    today : date
        Local reference date.

    Returns
    -------
    list[str]
        Duration labels aligned by calendar unit.
    """
    parts = [time_parts(task, today) for task in tasks]
    columns = zip(*(units for units, _ in parts))
    widths = [max(map(len, column)) for column in columns]
    result = []
    for units, status in parts:
        duration = " ".join(unit.rjust(w) for unit, w in zip(units, widths) if w)
        if status == "today":
            result.append(status.rjust(len(duration)))
        elif status:
            result.append(f"{duration} {status}")
        else:
            result.append(duration.rstrip())
    return result


def _aligned_cells(rows: Sequence[Sequence[tuple[str, str]]]) -> Iterator[str]:
    """Pad nonempty columns by terminal width before applying color.

    Parameters
    ----------
    rows : Sequence[Sequence[tuple[str, str]]]
        Rows of text and foreground color pairs.

    Yields
    ------
    str
        One padded, colored line.
    """
    widths = [max(get_cwidth(value) for value, _ in column) for column in zip(*rows)]
    for row in rows:
        cells = []
        for (value, shade), width in zip(row, widths, strict=True):
            if width:
                padding = " " * (width - get_cwidth(value))
                cells.append((color(value, shade) if value else "") + padding)
        yield "  ".join(cells).rstrip()


def aligned_rows(tasks: list[Task]) -> Iterator[str]:
    """Yield verbose rows with shared widths across open and closed groups.

    Parameters
    ----------
    tasks : list[Task]
        Todos in display order.

    Yields
    ------
    str
        One formatted todo without the checkbox.
    """
    today = date.today()
    rows = []
    for task, duration in zip(tasks, aligned_times(tasks, today), strict=True):
        title = task.text
        if len(title) > TITLE_LIMIT:
            title = title[:TITLE_LIMIT] + "..."
        if task.done:
            shade = Fore.LIGHTBLACK_EX
        else:
            overdue = task.due_date and task.due_date < today.isoformat()
            shade = Fore.RED if overdue else Fore.GREEN
        rows.append(
            (
                (title, Fore.LIGHTBLUE_EX),
                (task.project_label, Fore.CYAN),
                (" ".join(task.tag_labels), Fore.MAGENTA),
                ("" if task.done else f"!{task.priority}", priority_shade(task.priority)),
                (duration, shade),
            )
        )
    yield from _aligned_cells(rows)


def show(db: Connection, command: str, args: str) -> None:
    """Print a filtered todo list.

    Parameters
    ----------
    db : Connection
        Open mylog database.
    command : str
        List command including flags, for example ``-savs``.
    args : str
        Optional space-separated filters.
    """
    mode = ListMode.from_command(command)
    tokens, days = parse_lookback(args.split())
    if days is not None and mode.done is False:
        raise ValueError("Use --N with -sc or -sa to filter by closing date.")
    filters = parse(" ".join(tokens))
    if filters.text:
        raise ValueError("Filter with @project, #tag or !priority.")
    tasks = [task for _, task in storage.tasks(db, filters, done=mode.done)]
    if days is not None:
        today = date.today()
        tasks = [
            task
            for task in tasks
            if not task.done
            or (task.closed_on and 0 <= (today - date.fromisoformat(task.closed_on)).days < days)
        ]
    if not tasks:
        message("No matching todos." if args else "No todos to show.")
        return
    if mode.sort_tasks:
        tasks.sort(key=Task.sort_key)
    texts = (
        aligned_rows(tasks)
        if mode.verbose
        else (color(task.text, Fore.LIGHTBLUE_EX) for task in tasks)
    )
    previous_done = None
    for task, text in zip(tasks, texts, strict=True):
        if task.done != previous_done:
            print()
            previous_done = task.done
        marker = color("[x]", Fore.GREEN) if task.done else color("[ ]", Fore.CYAN)
        print(LIST_INDENT + marker, text)
    print()


def progress_bar(opened: int, total: int) -> str:
    """Render nine cells, reserving a full bar for completed groups.

    Parameters
    ----------
    opened : int
        Number of unfinished todos.
    total : int
        Number of todos in the group.

    Returns
    -------
    str
        Nine cells showing the completed share.
    """
    width = 9
    completed = total - opened
    if not completed:
        return "░" * width
    filled = width if not opened else min(width - 1, max(1, round(width * completed / total)))
    return color("█" * filled, Fore.GREEN) + "░" * (width - filled)


def show_counts(db: Connection, command: str) -> None:
    """Print completion counts and bars for projects or tags.

    Parameters
    ----------
    db : Connection
        Open database connection.
    command : str
        Command including any flags.
    """
    flags = command[2:]
    open_only = "o" in flags
    flags = flags.replace("o", "")
    if command.startswith("-p"):
        if "a" in flags and "c" in flags:
            raise ValueError("Choose either a (all) or c (closed), not both.")
        status = None if "a" in flags else "closed" if "c" in flags else "open"
        period = flags.replace("a", "").replace("c", "")
        cutoff = summary_cutoff(period, date.today())
        rows = list(storage.project_counts(db, cutoff, status=status))
        marker, style = "@", project_color
    else:
        cutoff = summary_cutoff(flags, date.today())
        rows = list(storage.tag_counts(db, cutoff))
        marker, style = "#", tag_color
    if open_only:
        rows = [row for row in rows if row[1] > 0]
        if not rows:
            message(
                "No matching projects with open todos."
                if marker == "@"
                else "No matching tags with open todos."
            )
            return
    if not rows:
        message("No closed projects." if marker == "@" else "No tags.")
        return
    width = max(get_cwidth(name) for name, _, _ in rows)
    digits = max(len(str(total)) for _, _, total in rows)
    for name, opened, total in rows:
        print()
        padding = " " * (width - get_cwidth(name))
        closed = total - opened
        percent = round(100 * closed / total) if total else 0
        counts = f"{closed:>{digits}} / {total:>{digits}}"
        title = marker + name
        stats = f"{padding}  {counts}  {progress_bar(opened, total)}  {percent:3}%"
        row = style(title) + stats if total else color(title + stats, Fore.LIGHTBLACK_EX)
        print(LIST_INDENT + row)
    print()
