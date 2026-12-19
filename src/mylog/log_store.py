"""Read and write timestamped entries and their metadata."""

import re
from collections.abc import Iterator, Sequence
from datetime import date

from sqlcipher3 import Connection

from .metadata import project_id, tag_id

type LogRow = tuple[str, str]


def recipients(db: Connection) -> list[str]:
    """List distinct feedback recipients in alphabetical order.

    Parameters
    ----------
    db : Connection
        Open database connection.

    Returns
    -------
    list[str]
        Distinct names in alphabetical order.
    """
    return [
        name
        for (name,) in db.execute(
            """
            SELECT recipient FROM feedback_settings
            UNION
            SELECT recipient FROM feedback
            ORDER BY recipient COLLATE NOCASE
            """
        )
    ]


def save_diary(db: Connection, text: str, *, idea: bool = False) -> None:
    """Save the original entry and link each distinct project and tag.

    Parameters
    ----------
    db : Connection
        Open database connection.
    text : str
        Diary text with inline mentions.
    idea : bool
        Append #idea unless the entry already contains that tag.
    """
    mentions = re.findall(r"(?<![\w@#])([@#])([\w-]+)", text.casefold())
    if idea and ("#", "idea") not in mentions:
        text += " #idea"
        mentions.append(("#", "idea"))
    with db:
        entry = db.execute("INSERT INTO diary(text) VALUES (?)", (text,)).lastrowid
        for marker, name in dict.fromkeys(mentions):
            if marker == "#":
                db.execute("INSERT INTO diary_tags VALUES (?, ?)", (entry, tag_id(db, name)))
            elif name != "none":
                db.execute(
                    "INSERT INTO diary_projects VALUES (?, ?)", (entry, project_id(db, name))
                )


def save_achievement(db: Connection, text: str) -> None:
    """Store an achievement with its trailing tags linked separately.

    Parameters
    ----------
    db : Connection
        Open database connection.
    text : str
        Achievement followed by optional tags.
    """
    tags = []
    while match := re.search(r"(?:^|\s)#([\w-]+)$", text):
        tags.append(match[1].casefold())
        text = text[: match.start()].rstrip()
    if not text.strip():
        raise ValueError("Enter an achievement before the tags.")
    with db:
        entry = db.execute("INSERT INTO achievements(text) VALUES (?)", (text,)).lastrowid
        for name in dict.fromkeys(reversed(tags)):
            db.execute("INSERT INTO achievement_tags VALUES (?, ?)", (entry, tag_id(db, name)))


def reminder_title(recipient: str) -> str:
    """Return the todo title shared by reminder creation and cleanup."""
    return f"Feedback for {recipient}"


def save_feedback(db: Connection, recipient: str, text: str) -> None:
    """Save feedback and remove the matching open or closed reminder atomically.

    Parameters
    ----------
    db : Connection
        Open database connection.
    recipient : str
        Feedback recipient.
    text : str
        Feedback to record.
    """
    with db:
        db.execute("INSERT INTO feedback(recipient, text) VALUES (?, ?)", (recipient, text))
        db.execute(
            """
            DELETE FROM tasks WHERE text = ? COLLATE NOCASE AND id IN (
                SELECT task_id FROM task_tags JOIN tags ON tags.id = task_tags.tag_id
                WHERE tags.name = 'feedback'
            )
            """,
            (reminder_title(recipient),),
        )


def save_protocol(db: Connection, project: str | None, text: str) -> None:
    """Save a multiline protocol with an optional project.

    Parameters
    ----------
    db : Connection
        Open database connection.
    project : str | None
        Project name without its prefix.
    text : str
        Protocol text with line breaks.
    """
    with db:
        db.execute(
            "INSERT INTO protocols(project_id, text) VALUES (?, ?)", (project_id(db, project), text)
        )


def feedback_for(db: Connection, name: str) -> Iterator[LogRow]:
    """Return feedback for one recipient, newest first.

    Parameters
    ----------
    db : Connection
        Open database connection.
    name : str
        Full recipient name.

    Returns
    -------
    Iterator[LogRow]
        Local date and feedback text.
    """
    return db.execute(
        """
        SELECT date(created_at, 'localtime'), text FROM feedback
        WHERE recipient = ? COLLATE NOCASE ORDER BY created_at DESC, id DESC
    """,
        (name,),
    )


def achievements(db: Connection) -> Iterator[LogRow]:
    """Return all achievements with local dates, newest first.

    Parameters
    ----------
    db : Connection
        Open database connection.

    Returns
    -------
    Iterator[LogRow]
        Local date and achievement text.
    """
    return db.execute("""
        SELECT date(created_at, 'localtime'), text FROM achievements
        ORDER BY created_at DESC, id DESC
    """)


def protocols(db: Connection, project: str) -> Iterator[LogRow]:
    """Return protocols for one project, including the unassigned group.

    Parameters
    ----------
    db : Connection
        Open database connection.
    project : str
        Project name without its prefix.

    Returns
    -------
    Iterator[LogRow]
        Local timestamp and protocol body.
    """
    return db.execute(
        """
        SELECT datetime(p.created_at, 'localtime'), p.text
        FROM protocols p LEFT JOIN projects ON projects.id = p.project_id
        WHERE coalesce(projects.name, 'none') = ?
        ORDER BY p.created_at DESC, p.id DESC
    """,
        (project,),
    )


def diary_entries(db: Connection, filters: Sequence[str]) -> Iterator[LogRow]:
    """Return diary entries matching every project and tag filter.

    Parameters
    ----------
    db : Connection
        Open database connection.
    filters : Sequence[str]
        Project and tag tokens to match together.

    Returns
    -------
    Iterator[LogRow]
        Local timestamp and original diary text.
    """
    conditions = []
    values = []
    for token in dict.fromkeys(filters):
        if token == "@none":
            conditions.append("NOT EXISTS (SELECT 1 FROM diary_projects WHERE diary_id = d.id)")
            continue
        if token.startswith("@"):
            conditions.append("""EXISTS (
                SELECT 1 FROM diary_projects JOIN projects ON project_id = projects.id
                WHERE diary_id = d.id AND projects.name = ?
            )""")
        else:
            conditions.append("""EXISTS (
                SELECT 1 FROM diary_tags JOIN tags ON tag_id = tags.id
                WHERE diary_id = d.id AND tags.name = ?
            )""")
        values.append(token[1:])
    where = " AND ".join(conditions) or "1"
    return db.execute(
        f"""
        SELECT datetime(d.created_at, 'localtime'), d.text FROM diary d
        WHERE {where} ORDER BY d.created_at DESC, d.id DESC
    """,
        values,
    )


def select_entries(
    db: Connection, mode: str, args: list[str], days: int | None = None
) -> Iterator[LogRow]:
    """Select the same newest-first rows for viewing and exporting.

    Parameters
    ----------
    db : Connection
        Open mylog database.
    mode : str
        Log category.
    args : list of str
        Recipient, project or diary filters, depending on the category.
    days : int or None
        Number of local calendar days to include, counting today.

    Returns
    -------
    Iterator[LogRow]
        Local date or timestamp and entry text.
    """
    rows = _entries_for_mode(db, mode, args)
    if days is None:
        return rows
    today = date.today()
    return (row for row in rows if 0 <= (today - date.fromisoformat(row[0][:10])).days < days)


def _entries_for_mode(db: Connection, mode: str, args: list[str]) -> Iterator[LogRow]:
    """Validate category filters and return the matching entries."""
    if mode == "diary":
        if any(not re.fullmatch(r"[@#][\w-]+", arg) for arg in args):
            raise ValueError("Filter diary entries with @project or #tag.")
        return diary_entries(db, [arg.casefold() for arg in args])
    if mode == "protocol":
        if len(args) != 1 or not re.fullmatch(r"@[\w-]+", args[0]):
            raise ValueError("Provide one protocol project, e.g. @home or @none.")
        return protocols(db, args[0][1:].casefold())
    if mode == "feedback":
        name = " ".join(args).strip()
        if not name:
            raise ValueError("Provide the feedback recipient's name.")
        return feedback_for(db, name)
    if mode in ("achievement", "achievements"):
        if args:
            raise ValueError("Achievements do not take a project or recipient.")
        return achievements(db)
    raise ValueError("Choose diary, protocol, achievement or feedback.")
