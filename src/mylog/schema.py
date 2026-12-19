"""Create tables and upgrade older databases in one transaction."""

import sqlite3

import sqlcipher3

type Connection = sqlcipher3.Connection | sqlite3.Connection


def initialize(db: Connection) -> None:
    """Create missing tables and apply pending migrations atomically.

    Parameters
    ----------
    db : Connection
        Open database connection.
    """
    db.execute("PRAGMA foreign_keys = ON")
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT, done INTEGER DEFAULT 0,
                open_time TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, close_time TEXT
            )
        """)
        db.execute("CREATE TABLE IF NOT EXISTS projects (id INTEGER PRIMARY KEY, name TEXT UNIQUE)")
        if "status" not in {row[1] for row in db.execute("PRAGMA table_info(projects)")}:
            db.execute("""
                ALTER TABLE projects ADD COLUMN status TEXT NOT NULL DEFAULT 'open'
                CHECK(status IN ('open', 'closed'))
            """)
        db.execute("CREATE TABLE IF NOT EXISTS tags (id INTEGER PRIMARY KEY, name TEXT UNIQUE)")
        columns = {row[1] for row in db.execute("PRAGMA table_info(tasks)")}
        if "due_date" not in columns:
            db.execute("ALTER TABLE tasks ADD COLUMN due_date TEXT")
        if "project_id" not in columns:
            db.execute("ALTER TABLE tasks ADD COLUMN project_id INTEGER REFERENCES projects(id)")
        if "priority" not in columns:
            db.execute(
                "ALTER TABLE tasks ADD COLUMN priority INTEGER NOT NULL DEFAULT 0 CHECK(priority BETWEEN 0 AND 3)"
            )
        db.execute("""
            CREATE TABLE IF NOT EXISTS task_tags (
                task_id INTEGER REFERENCES tasks(id) ON DELETE CASCADE,
                tag_id INTEGER REFERENCES tags(id),
                PRIMARY KEY (task_id, tag_id)
            )
        """)
        _create_log_tables(db)
        _ensure_unique_titles(db)
        if next(db.execute("PRAGMA user_version"))[0] == 0:
            # Version 1 makes !1 high and !3 low. Preserve existing priorities.
            db.execute("UPDATE tasks SET priority = 4 - priority WHERE priority IN (1, 3)")
            db.execute("PRAGMA user_version = 1")


def _ensure_unique_titles(db: Connection) -> None:
    """Keep the oldest open copy and suffix other duplicate titles.

    Parameters
    ----------
    db : Connection
        Open database connection.
    """
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='index' AND name='unique_task_title'"
    ).fetchone():
        return

    # Reserve every original title before naming duplicates. Prefer open tasks.
    rows = db.execute("SELECT id, text FROM tasks ORDER BY done, id").fetchall()
    reserved = {text for _, text in rows}
    seen = set()
    for task_id, text in rows:
        if text not in seen:
            seen.add(text)
            continue
        renamed = f"{text} ({task_id})"
        while renamed in reserved:
            renamed += f" ({task_id})"
        reserved.add(renamed)
        db.execute("UPDATE tasks SET text = ? WHERE id = ?", (renamed, task_id))
    db.execute("CREATE UNIQUE INDEX unique_task_title ON tasks(text)")


def _create_log_tables(db: Connection) -> None:
    """Create log tables and their project and tag links.

    Parameters
    ----------
    db : Connection
        Open database connection.
    """
    db.execute("""
        CREATE TABLE IF NOT EXISTS diary (
            id INTEGER PRIMARY KEY, text TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS achievements (
            id INTEGER PRIMARY KEY, text TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS feedback (
            id INTEGER PRIMARY KEY, recipient TEXT NOT NULL, text TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS feedback_settings (
            recipient TEXT PRIMARY KEY COLLATE NOCASE,
            days INTEGER NOT NULL DEFAULT 0 CHECK(days >= 0)
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS protocols (
            id INTEGER PRIMARY KEY, project_id INTEGER REFERENCES projects(id),
            text TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS diary_projects (
            diary_id INTEGER REFERENCES diary(id) ON DELETE CASCADE,
            project_id INTEGER REFERENCES projects(id),
            PRIMARY KEY (diary_id, project_id)
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS diary_tags (
            diary_id INTEGER REFERENCES diary(id) ON DELETE CASCADE,
            tag_id INTEGER REFERENCES tags(id),
            PRIMARY KEY (diary_id, tag_id)
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS achievement_tags (
            achievement_id INTEGER REFERENCES achievements(id) ON DELETE CASCADE,
            tag_id INTEGER REFERENCES tags(id),
            PRIMARY KEY (achievement_id, tag_id)
        )
    """)
