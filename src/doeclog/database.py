"""Password-protected SQLCipher connections and one-time SQLite conversion."""

import os
import warnings
from contextlib import closing
from getpass import GetPassWarning, getpass
from pathlib import Path
from tempfile import TemporaryDirectory

import sqlcipher3 as sql

SQLITE_HEADER = b"SQLite format 3\x00"


class UnlockError(Exception):
    """Indicate that the database could not be opened safely."""


def password(setup: bool) -> str:
    """Read a hidden passphrase and confirm it during setup.

    Parameters
    ----------
    setup : bool
        Ask for confirmation when creating a password.

    Returns
    -------
    str
        Nonempty passphrase.
    """
    with warnings.catch_warnings():
        # Never let getpass fall back to echoing input.
        warnings.simplefilter("error", GetPassWarning)
        if setup:
            print("Set a strong database passphrase. A lost password cannot be recovered.")
        secret = getpass("New password: " if setup else "Password: ")
        if not secret.strip() or "\x00" in secret:
            raise UnlockError("Enter a nonempty password.")
        if setup and secret != getpass("Confirm password: "):
            raise UnlockError("Passwords did not match. Nothing was changed.")
        return secret


def unlock(path: Path, secret: str) -> sql.Connection:
    """Open a keyed connection and verify access to the schema.

    Parameters
    ----------
    path : Path
        Database path.
    secret : str
        Database passphrase.

    Returns
    -------
    sql.Connection
        Verified connection to close after use.
    """
    db = sql.connect(str(path), cached_statements=0)
    try:
        db.set_key(secret.encode("utf-8"))
        if not db.execute("PRAGMA cipher_version").fetchone():
            raise UnlockError("SQLCipher is unavailable.")
        db.execute("PRAGMA cipher_log_level = NONE")
        db.execute("PRAGMA temp_store = MEMORY")
        db.execute("SELECT count(*) FROM sqlite_master").fetchone()
        return db
    except BaseException:
        db.close()
        raise


def verify_copy(source: sql.Connection, target: sql.Connection) -> None:
    """Check integrity, table names and row contents before migration.

    Parameters
    ----------
    source : sql.Connection
        Original SQLite database.
    target : sql.Connection
        Reopened encrypted database.
    """
    if target.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise UnlockError("Encrypted database integrity check failed.")
    tables = "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    if source.execute(tables).fetchall() != target.execute(tables).fetchall():
        raise UnlockError("Encrypted database is missing tables.")
    for (name,) in source.execute(tables):
        quoted = name.replace('"', '""')
        query = f'SELECT * FROM "{quoted}" ORDER BY rowid'
        if source.execute(query).fetchall() != target.execute(query).fetchall():
            raise UnlockError("Encrypted database verification failed.")


def encrypt_existing(path: Path, secret: str) -> None:
    """Replace a plaintext database with a verified SQLCipher copy.

    Parameters
    ----------
    path : Path
        Original SQLite database.
    secret : str
        Confirmed passphrase for the encrypted copy.
    """
    original = path.stat()
    with (
        TemporaryDirectory(dir=path.parent) as directory,
        closing(sql.connect(str(path), cached_statements=0)) as source,
    ):
        target = Path(directory) / "encrypted.db"
        source.execute("PRAGMA temp_store = MEMORY")
        source.execute("PRAGMA locking_mode = EXCLUSIVE")
        source.execute("BEGIN EXCLUSIVE")
        if next(source.execute("PRAGMA journal_mode"))[0] != "delete":
            raise UnlockError("Migration requires the default SQLite journal mode.")
        version = next(source.execute("PRAGMA user_version"))[0]
        source.execute("ATTACH DATABASE ? AS encrypted KEY ?", (str(target), secret))
        source.execute("SELECT sqlcipher_export('encrypted')").fetchone()
        source.execute(f"PRAGMA encrypted.user_version = {version}")
        source.commit()
        source.execute("DETACH DATABASE encrypted")
        target.chmod(0o600)
        with closing(unlock(target, secret)) as check:
            verify_copy(source, check)
        # Keep the original in place until the encrypted file has been reopened.
        if not os.path.samestat(path.stat(), original):
            raise UnlockError("Database changed during setup. Restart the app.")
        target.replace(path)


def open_database() -> sql.Connection:
    """Prompt for a passphrase and open the local database.

    Returns
    -------
    Connection
        Unlocked SQLCipher connection owned by the caller.

    Raises
    ------
    UnlockError
        If password entry, migration or authentication fails.
    """
    path = Path.home() / ".doeclog.db"
    try:
        if path.is_symlink():
            raise UnlockError("Refusing to replace a database symlink.")
        exists = path.exists()
        header = None
        if exists:
            with path.open("rb") as file:
                header = file.read(len(SQLITE_HEADER))
        setup = not header or header == SQLITE_HEADER
        secret = password(setup)
        if header == SQLITE_HEADER:
            encrypt_existing(path, secret)
        elif not exists:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        elif not header:
            path.chmod(0o600)
        return unlock(path, secret)
    except GetPassWarning as exc:
        raise UnlockError("Use an interactive terminal for password entry.") from exc
    except sql.DatabaseError as exc:
        raise UnlockError("Cannot open database. Check the password and database file.") from exc
