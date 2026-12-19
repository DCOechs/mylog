"""Shared project and tag lookups within the caller's transaction."""

from sqlcipher3 import Connection


def project_id(db: Connection, name: str | None) -> int | None:
    """Find or create a project ID, mapping the reserved name none to NULL.

    Parameters
    ----------
    db : Connection
        Open database connection.
    name : str | None
        Project name, or none for an unassigned entry.

    Returns
    -------
    int | None
        Project ID or None for an unassigned entry.
    """
    if not name or name == "none":
        return None
    db.execute("INSERT OR IGNORE INTO projects(name) VALUES (?)", (name,))
    return next(db.execute("SELECT id FROM projects WHERE name = ?", (name,)))[0]


def tag_id(db: Connection, name: str) -> int:
    """Find or create a tag ID in the current transaction.

    Parameters
    ----------
    db : Connection
        Open database connection.
    name : str
        Name without a metadata prefix.

    Returns
    -------
    int
        Existing or newly created tag ID.
    """
    db.execute("INSERT OR IGNORE INTO tags(name) VALUES (?)", (name,))
    return next(db.execute("SELECT id FROM tags WHERE name = ?", (name,)))[0]
