"""Store todos and summarize completion by project or tag."""

from collections.abc import Iterator

from sqlcipher3 import Connection

from .database import open_database
from .metadata import project_id, tag_id
from .schema import initialize
from .task import Task


def connect() -> Connection:
    """Return an unlocked, initialized database for the caller to close.

    Returns
    -------
    Connection
        Unlocked database owned by the caller.
    """
    db = open_database()
    try:
        initialize(db)
        return db
    except BaseException:
        db.close()
        raise


def tasks(
    db: Connection,
    filters: Task | None = None,
    *,
    done: bool | None = False,
    title: str | None = None,
) -> Iterator[tuple[int, Task]]:
    """Yield matching todos in creation order, grouped by status.

    Parameters
    ----------
    db : Connection
        Open Doeclog database.
    filters : Task, optional
        All supplied metadata must match.
    done : bool or None
        False selects open todos, True closed todos and None both.
    title : str, optional
        Restrict the query to one exact title.

    Yields
    ------
    tuple[int, Task]
        Database ID and todo, closed group first.
    """
    title_clause = "AND t.text = :title" if title is not None else ""
    rows = db.execute(
        f"""
        SELECT t.id, t.text, p.name, group_concat(g.name), t.priority, t.done, t.due_date,
               date(t.open_time, 'localtime'), date(t.close_time, 'localtime')
        FROM tasks t
        LEFT JOIN projects p ON p.id = t.project_id
        LEFT JOIN task_tags tt ON tt.task_id = t.id
        LEFT JOIN tags g ON g.id = tt.tag_id
        WHERE (:done IS NULL OR t.done = :done) {title_clause}
        GROUP BY t.id ORDER BY t.done DESC, t.id
    """,
        {"done": done, "title": title},
    )
    for task_id, text, project, tags, priority, closed, due_date, opened_on, closed_on in rows:
        task = Task(
            text,
            project,
            tuple(tags.split(",")) if tags else (),
            priority,
            done=bool(closed),
            due_date=due_date,
            opened_on=opened_on,
            closed_on=closed_on,
        )
        if filters is None or task.matches(filters):
            yield task_id, task


def suggestions(db: Connection, marker: str) -> list[str]:
    """List values with the requested metadata prefix.

    Parameters
    ----------
    db : Connection
        Open database connection.
    marker : str
        Metadata prefix, one of @, # or !.

    Returns
    -------
    list[str]
        Prefixed completion candidates.
    """
    if marker == "!":
        return ["!0", "!1", "!2", "!3"]
    query = (
        "SELECT name FROM projects ORDER BY name"
        if marker == "@"
        else "SELECT name FROM tags ORDER BY name"
    )
    options = [marker + name for (name,) in db.execute(query)]
    if marker == "@":
        options.append("@none")
    return options


def titles(db: Connection, *, include_closed: bool = False) -> Iterator[str]:
    """Yield titles for completion without loading task metadata.

    Parameters
    ----------
    db : Connection
        Open database connection.
    include_closed : bool
        Include completed todos in the suggestions.

    Returns
    -------
    Iterator[str]
        Todo titles without metadata.
    """
    rows = db.execute(
        "SELECT text FROM tasks WHERE done = 0 OR ? ORDER BY done DESC, id",
        (include_closed,),
    )
    return (text for (text,) in rows)


def add(db: Connection, task: Task) -> None:
    """Insert a unique todo and its metadata in one transaction.

    Parameters
    ----------
    db : Connection
        Open database connection.
    task : Task
        Todo to process.
    """
    if not task.text:
        raise ValueError("Enter a title for the todo.")
    with db:
        row = db.execute(
            "INSERT INTO tasks(text, due_date) VALUES (?, ?) ON CONFLICT(text) DO NOTHING",
            (task.text, task.due_date),
        )
        if not row.rowcount or row.lastrowid is None:
            raise ValueError("A todo with this title already exists. Check -sa.")
        _save_metadata(db, row.lastrowid, task)


def edit(db: Connection, task_id: int, task: Task) -> None:
    """Update an open todo without changing its title or dates.

    Parameters
    ----------
    db : Connection
        Open database connection.
    task_id : int
        Stored todo ID.
    task : Task
        Original todo, left unchanged on cancellation.
    """
    with db:
        _save_metadata(db, task_id, task)


def _save_metadata(db: Connection, task_id: int, task: Task) -> None:
    """Replace project, priority and tags within the current transaction.

    Parameters
    ----------
    db : Connection
        Open database connection.
    task_id : int
        Stored todo ID.
    task : Task
        Todo to process.
    """
    row = db.execute(
        """
        UPDATE tasks SET project_id = ?, priority = ?
        WHERE id = ? AND done = 0
    """,
        (project_id(db, task.project), task.priority or 0, task_id),
    )
    if not row.rowcount:
        raise ValueError("This todo is no longer open.")
    db.execute("DELETE FROM task_tags WHERE task_id = ?", (task_id,))
    for tag in task.tags:
        db.execute("INSERT INTO task_tags VALUES (?, ?)", (task_id, tag_id(db, tag)))


def task_id_by_title(db: Connection, title: str) -> int:
    """Find an open or closed todo by its exact title.

    Parameters
    ----------
    db : Connection
        Open database connection.
    title : str
        Exact todo title.

    Returns
    -------
    int
        Matching ID, regardless of completion state.
    """
    row = db.execute("SELECT id FROM tasks WHERE text = ?", (title,)).fetchone()
    if row is None:
        raise ValueError("No matching todo.")
    return row[0]


def delete_task(db: Connection, task_id: int) -> None:
    """Delete a todo and its links while keeping shared tags.

    Parameters
    ----------
    db : Connection
        Open database connection.
    task_id : int
        Stored todo ID.
    """
    with db:
        if not db.execute("DELETE FROM tasks WHERE id = ?", (task_id,)).rowcount:
            raise ValueError("No matching todo.")


def close_task(db: Connection, task_id: int) -> int:
    """Mark an open todo complete and return the affected row count.

    Parameters
    ----------
    db : Connection
        Open database connection.
    task_id : int
        Stored todo ID.

    Returns
    -------
    int
        One if the todo was closed, otherwise zero.
    """
    with db:
        return db.execute(
            "UPDATE tasks SET done = 1, close_time = CURRENT_TIMESTAMP WHERE id = ? AND done = 0",
            (task_id,),
        ).rowcount


def set_due_date(db: Connection, task_id: int, due_date: str) -> None:
    """Update the ISO deadline of one open todo.

    Parameters
    ----------
    db : Connection
        Open database connection.
    task_id : int
        Stored todo ID.
    due_date : str
        Validated ISO date.
    """
    with db:
        row = db.execute(
            "UPDATE tasks SET due_date = ? WHERE id = ? AND done = 0",
            (due_date, task_id),
        )
        if not row.rowcount:
            raise ValueError("This todo is no longer open.")


def close_project(db: Connection, name: str) -> None:
    """Close an existing open project without changing its todos."""
    with db:
        row = db.execute(
            "UPDATE projects SET status = 'closed' WHERE name = ? AND status = 'open'", (name,)
        )
        if not row.rowcount:
            raise ValueError(f"No open project named @{name}.")


def project_counts(
    db: Connection, cutoff: str | None = None, *, status: str | None = "open"
) -> Iterator[tuple[str, int, int]]:
    """Yield project, open count and total through an optional cutoff.

    Parameters
    ----------
    db : Connection
        Open database connection.
    cutoff : str | None
        Inclusive ISO deadline, or None for all todos.
    status : str | None
        Project status to include, or None for all projects.

    Yields
    ------
    tuple[str, int, int]
        Project name, open count and total count.
    """
    yield from db.execute(
        """
        SELECT p.name, count(t.id) FILTER (WHERE t.done = 0), count(t.id)
        FROM projects p LEFT JOIN tasks t ON t.project_id = p.id
            AND (:cutoff IS NULL OR t.due_date <= :cutoff)
        WHERE :status IS NULL OR p.status = :status
        GROUP BY p.id ORDER BY p.name
    """,
        {"cutoff": cutoff, "status": status},
    )
    if status == "closed":
        return
    yield from db.execute(
        """
        SELECT 'none', count(*) FILTER (WHERE done = 0), count(*)
        FROM tasks WHERE project_id IS NULL AND (:cutoff IS NULL OR due_date <= :cutoff)
    """,
        {"cutoff": cutoff},
    )


def tag_counts(db: Connection, cutoff: str | None = None) -> Iterator[tuple[str, int, int]]:
    """Return tag, open count and total through an optional cutoff.

    Parameters
    ----------
    db : Connection
        Open database connection.
    cutoff : str | None
        Inclusive ISO deadline, or None for all todos.

    Returns
    -------
    Iterator[tuple[str, int, int]]
        Tag name, open count and total count.
    """
    return db.execute(
        """
        SELECT g.name, count(t.id) FILTER (WHERE t.done = 0), count(t.id)
        FROM tags g
        LEFT JOIN task_tags tt ON tt.tag_id = g.id
        LEFT JOIN tasks t ON t.id = tt.task_id
            AND (:cutoff IS NULL OR t.due_date <= :cutoff)
        GROUP BY g.id ORDER BY g.name
    """,
        {"cutoff": cutoff},
    )
