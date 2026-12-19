"""Encrypted database lifecycle tests."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from doeclog import database, storage


class DatabaseTests(unittest.TestCase):
    """Check setup, authentication and safe migration."""

    def setUp(self) -> None:
        """Prepare isolated test state."""
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=home))
        self.enterContext(patch("builtins.print"))
        self.path = home / ".doeclog.db"
        self.secret = "a test passphrase with ' and ä"
        self.prompt = self.enterContext(patch.object(database, "getpass", return_value=self.secret))

    def legacy(self) -> None:
        """Create a plaintext database with a todo and a diary entry."""
        with closing(sqlite3.connect(self.path)) as db:
            storage.initialize(db)
            db.execute("INSERT INTO tasks(text, priority) VALUES ('private task', 1)")
            db.execute("INSERT INTO diary(text) VALUES ('private diary')")
            db.commit()

    def test_create_and_unlock(self) -> None:
        """Prompt once when reopening an encrypted database."""
        storage.connect().close()
        self.assertEqual(self.prompt.call_count, 2)
        storage.connect().close()
        self.assertEqual(self.prompt.call_count, 3)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.path.read_bytes().startswith(database.SQLITE_HEADER))

    def test_upgrade(self) -> None:
        """Preserve data and reject unauthenticated reads."""
        self.legacy()
        with closing(storage.connect()) as db:
            self.assertEqual(
                db.execute("SELECT text, priority FROM tasks").fetchone(), ("private task", 1)
            )
            self.assertEqual(db.execute("SELECT text FROM diary").fetchone(), ("private diary",))
        encrypted = self.path.read_bytes()
        self.assertNotIn(b"private task", encrypted)
        self.assertNotIn(b"private diary", encrypted)
        with closing(sqlite3.connect(self.path)) as plain, self.assertRaises(sqlite3.DatabaseError):
            plain.execute("SELECT * FROM sqlite_master").fetchall()
        self.prompt.return_value = "wrong password"
        with self.assertRaises(database.UnlockError):
            storage.connect()
        self.assertEqual(self.path.read_bytes(), encrypted)
        self.prompt.return_value = self.secret
        storage.connect().close()

    def test_setup_failure_preserves_original(self) -> None:
        """Keep plaintext intact if setup or verification fails."""
        self.legacy()
        original = self.path.read_bytes()
        for answers in ([""], ["one", "two"], [self.secret, self.secret]):
            self.prompt.side_effect = answers
            with (
                patch.object(database, "verify_copy", side_effect=database.UnlockError),
                self.assertRaises(database.UnlockError),
            ):
                storage.connect()
            self.assertEqual(self.path.read_bytes(), original)
            self.assertEqual(list(self.path.parent.iterdir()), [self.path])
