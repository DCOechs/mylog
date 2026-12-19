"""Configure feedback intervals and maintain overdue reminders."""

from colorama import Fore
from sqlcipher3 import Connection

from . import log_store
from .display import color, message
from .edit_input import read_text
from .metadata import tag_id


def configure(db: Connection) -> None:
    """Collect recipient and interval changes before saving them together."""
    saved = dict(db.execute("SELECT recipient, days FROM feedback_settings"))
    intervals = {name.casefold(): days for name, days in saved.items()}
    names = {name.casefold(): name for name in log_store.recipients(db)}
    names.update({name.casefold(): name for name in saved})

    print(color("\nFeedback recipients", Fore.CYAN))
    if not names:
        print("    No recipients yet.")
    for key, name in names.items():
        days = intervals.get(key, 0)
        interval = "unspecified" if not days else "1 day" if days == 1 else f"{days} days"
        print(f"    {name}  ({interval})")

    while True:
        name = read_text(color("Add recipient (Enter to finish)> ", Fore.CYAN)).strip()
        if not name:
            break
        if name.casefold() in names:
            message(color("Already listed", Fore.YELLOW), name)
        else:
            names[name.casefold()] = name

    if not names:
        return
    print("Interval in days. Enter keeps the current value. 0 disables reminders.")
    for key, name in names.items():
        current = intervals.get(key, 0)
        while True:
            answer = read_text(color(f"{name} [{current}]> ", Fore.CYAN)).strip()
            if not answer:
                intervals[key] = current
                break
            if answer.isdecimal() and len(answer) <= 19 and int(answer) < 2**63:
                intervals[key] = int(answer)
                break
            message(color("Enter a nonnegative whole number of days.", Fore.YELLOW))

    with db:
        for key, name in names.items():
            db.execute(
                """INSERT INTO feedback_settings(recipient, days) VALUES (?, ?)
                   ON CONFLICT(recipient) DO UPDATE SET days = excluded.days""",
                (name, intervals[key]),
            )
    message(color("Saved", Fore.GREEN), "feedback settings")


def update_reminders(db: Connection) -> None:
    """Keep reminders at priority zero with a stable local due date."""
    with db:
        due = db.execute("""
            WITH history AS (
                SELECT s.recipient, s.days, max(date(f.created_at, 'localtime')) AS last_day
                FROM feedback_settings s
                LEFT JOIN feedback f ON s.recipient = f.recipient
                    AND date(f.created_at, 'localtime') <= date('now', 'localtime')
                WHERE s.days > 0
                GROUP BY s.recipient
            )
            SELECT recipient, date(last_day, days || ' days')
            FROM history
            WHERE last_day IS NULL OR date(last_day, days || ' days') <= date('now', 'localtime')
            ORDER BY recipient
        """).fetchall()
        if not due:
            return
        feedback_tag = tag_id(db, "feedback")
        for name, deadline in due:
            # Without history, keep the first reminder date across restarts.
            row = db.execute(
                """
                INSERT INTO tasks(text, priority, due_date)
                VALUES (:title, 0, coalesce(:deadline, date('now', 'localtime')))
                ON CONFLICT(text) DO UPDATE SET
                    priority = 0,
                    due_date = coalesce(:deadline, tasks.due_date, date(open_time, 'localtime')),
                    open_time = CASE WHEN done THEN CURRENT_TIMESTAMP ELSE open_time END,
                    done = 0, close_time = NULL
                RETURNING id
                """,
                {"title": log_store.reminder_title(name), "deadline": deadline},
            )
            task_id = row.fetchall()[0][0]
            db.execute(
                "INSERT OR IGNORE INTO task_tags(task_id, tag_id) VALUES (?, ?)",
                (task_id, feedback_tag),
            )
