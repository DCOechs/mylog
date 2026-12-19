"""Calendar calculations for deadlines, completion times and summaries."""

import re
from calendar import monthrange
from datetime import date, timedelta

from .task import Task


def parse_lookback(tokens: list[str]) -> tuple[list[str], int | None]:
    """Separate an optional --N calendar-day window from filters."""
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
    return filters, days


def calendar_interval(start: date, end: date) -> tuple[int, int, int]:
    """Split an ordered date range into calendar units.

    Parameters
    ----------
    start, end : date
        Inclusive endpoints in chronological order.

    Returns
    -------
    tuple of int
        Whole years, remaining months and days.
    """
    months = (end.year - start.year) * 12 + end.month - start.month

    # Clamp the monthly anniversary to the last day of shorter months.
    def anniversary(offset: int) -> date:
        """Clamp the original day to the target month.

        Parameters
        ----------
        offset : int
            Months from the start date.

        Returns
        -------
        date
            Target date, clamped to the last day of the month.
        """
        year, month = divmod(start.month - 1 + offset, 12)
        year += start.year
        month += 1
        return date(year, month, min(start.day, monthrange(year, month)[1]))

    if anniversary(months) > end:
        months -= 1
    days = (end - anniversary(months)).days
    years, months = divmod(months, 12)
    return years, months, days


def time_parts(task: Task, today: date) -> tuple[tuple[str, str, str], str]:
    """Return year, month and day labels plus the deadline status.

    Parameters
    ----------
    task : Task
        Todo to process.
    today : date
        Local reference date.

    Returns
    -------
    tuple[tuple[str, str, str], str]
        Year, month and day labels plus an optional status.
    """
    if task.done:
        if not task.opened_on or not task.closed_on:
            return ("", "", ""), ""
        start = date.fromisoformat(task.opened_on)
        end = date.fromisoformat(task.closed_on)
        if start == end:
            return ("", "", "0d"), ""
        status = ""
    else:
        if not task.due_date:
            return ("", "", ""), ""
        due = date.fromisoformat(task.due_date)
        if due == today:
            return ("", "", ""), "today"
        start, end = sorted((today, due))
        status = "overdue" if due < today else ""

    years, months, days = calendar_interval(start, end)
    units = (
        f"{years}y" if years else "",
        f"{months}m" if months else "",
        f"{days}d" if days else "",
    )
    return units, status


def summary_cutoff(period: str, today: date) -> str | None:
    """Return the inclusive ISO date for a period, or None for all dates.

    Parameters
    ----------
    period : str
        Today (t), week (w), month (m) or empty for all dates.
    today : date
        Local reference date.

    Returns
    -------
    str | None
        Last included date, or None for no cutoff.
    """
    if not period:
        return None
    if period == "t":
        return today.isoformat()
    if period == "w":
        return (today + timedelta(days=6 - today.weekday())).isoformat()
    if period == "m":
        return today.replace(day=monthrange(today.year, today.month)[1]).isoformat()
    raise ValueError("Choose one period: t (today), w (week), or m (month).")
