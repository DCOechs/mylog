"""Log entry and persistence tests."""

from unittest.mock import patch

from mylog import cli, log_store, logs, storage
from mylog.edit_input import EditCancelled, prompt_text
from tests.support import DatabaseCase, keyboard_input


class LogTests(DatabaseCase):
    """Check draft handling and shared metadata."""

    def setUp(self) -> None:
        """Prepare isolated test state."""
        super().setUp()
        self.enterContext(patch("builtins.print"))

    def rows(self, sql: str) -> list[tuple[object, ...]]:
        """Fetch all rows for a test query."""
        return self.db.execute(sql).fetchall()

    def record(self, mode: str, *answers: str | type[EditCancelled]) -> None:
        """Supply prompt answers to one logging session."""
        with patch.object(logs, "read_entry", side_effect=answers):
            logs.record(self.db, mode)

    def test_diary(self) -> None:
        """Link distinct mentions while preserving the original text."""
        text = "At @Home, then @work. #News and #fun! @home #news a@b.com !2 !!2026-01-01"
        self.record("diary", text)
        self.assertEqual(
            self.rows("SELECT text FROM diary WHERE created_at IS NOT NULL"), [(text,)]
        )
        self.assertEqual(
            self.rows("""
            SELECT name FROM projects JOIN diary_projects ON projects.id = project_id
            WHERE diary_id = 1 ORDER BY name
        """),
            [("home",), ("work",)],
        )
        self.assertEqual(
            self.rows("""
            SELECT name FROM tags JOIN diary_tags ON tags.id = tag_id
            WHERE diary_id = 1 ORDER BY name
        """),
            [("fun",), ("news",)],
        )
        self.assertFalse(self.rows("SELECT * FROM tasks"))

    def test_idea(self) -> None:
        """Tag ideas once, preserve other mentions and discard empty drafts."""
        with patch.object(logs, "read_text", side_effect=["Try @home #fun", "An #Idea", ""]):
            cli.dispatch(self.db, "-idea")
            cli.dispatch(self.db, "-idea")
            with self.assertRaises(EditCancelled):
                cli.dispatch(self.db, "-idea")
        self.assertEqual(
            self.rows("SELECT text FROM diary ORDER BY id"),
            [("Try @home #fun #idea",), ("An #Idea",)],
        )
        rows = log_store.diary_entries(self.db, ["#idea", "@home", "#fun"])
        self.assertEqual([text for _, text in rows], ["Try @home #fun #idea"])

    def test_achievement(self) -> None:
        """Extract only trailing tags from an achievement."""
        self.record("achievement", "Got #1 in the race #sport #fun #Sport")
        self.assertEqual(self.rows("SELECT text FROM achievements"), [("Got #1 in the race",)])
        self.assertEqual(
            self.rows("""
            SELECT name FROM tags JOIN achievement_tags ON tags.id = tag_id ORDER BY name
        """),
            [("fun",), ("sport",)],
        )

    def test_feedback_completion(self) -> None:
        """Suggest each recipient once across multiple entries."""
        self.record("feedback", "Ada Lovelace", "Good review.")
        self.record("feedback", "Ada Lovelace", "Great work!")
        self.assertEqual(log_store.recipients(self.db), ["Ada Lovelace"])
        self.assertEqual(
            self.rows("SELECT text FROM feedback ORDER BY id"),
            [("Good review.",), ("Great work!",)],
        )

    def test_protocol(self) -> None:
        """Preserve line breaks and allow unassigned protocols."""
        with keyboard_input("First\r\r  second\r\\quit\r"):
            text = prompt_text("Protocol> ", protocol=True)
        self.assertEqual(text, "First\n\n  second")
        self.record("protocol", "@Home", text)
        self.record("protocol", "none", "Unassigned")
        self.assertEqual(
            self.rows("""
            SELECT name, text FROM protocols LEFT JOIN projects ON project_id = projects.id
            ORDER BY protocols.id
        """),
            [("home", text), (None, "Unassigned")],
        )

    def test_blank_protocol_project(self) -> None:
        """Accept Enter for an unassigned protocol but still require a body."""
        with patch.object(logs, "read_text", side_effect=["", "Notes", "", ""]):
            logs.record(self.db, "protocol")
            with self.assertRaises(EditCancelled):
                logs.record(self.db, "protocol")
        self.assertEqual(self.rows("SELECT project_id, text FROM protocols"), [(None, "Notes")])

    def test_protocol_escape(self) -> None:
        """Discard pending protocol input on Escape."""
        with keyboard_input("First\rSecond\x1b"), self.assertRaises(EditCancelled):
            prompt_text("Protocol> ", protocol=True)

    def test_cancel_at_each_prompt(self) -> None:
        """Avoid partial writes on Escape."""
        for mode in logs.MODES:
            with self.assertRaises(EditCancelled):
                self.record(mode, EditCancelled)
        for mode in ("feedback", "protocol"):
            with self.assertRaises(EditCancelled):
                self.record(mode, "Draft", EditCancelled)
        for table in ("feedback", "protocols", "projects", "diary", "achievements"):
            self.assertFalse(self.rows(f"SELECT * FROM {table}"))

    def test_returns_to_todos(self) -> None:
        """Resume todo entry after saving or cancelling a log."""
        commands = ["-log diary", "Buy tea", "-log achievement", "Read book", "-q"]
        with (
            patch.object(cli, "read", side_effect=commands),
            patch.object(cli, "read_text", return_value="y"),
            patch.object(logs, "read_entry", side_effect=["Today", EditCancelled]),
        ):
            cli.main()
        self.assertEqual(self.rows("SELECT text FROM diary"), [("Today",)])
        self.assertEqual(
            self.rows("SELECT text FROM tasks ORDER BY id"), [("Buy tea",), ("Read book",)]
        )

    def test_metadata_shared_across_todos_and_logs(self) -> None:
        """Reuse metadata without counting logs as todos."""
        cli.dispatch(self.db, "Make tea @home #food")
        self.record("diary", "Tea @HOME #food")
        self.record("achievement", "Brewed tea #Food")
        self.record("protocol", "@home", "Notes")
        self.assertEqual(self.rows("SELECT name FROM projects"), [("home",)])
        self.assertEqual(self.rows("SELECT name FROM tags"), [("food",)])
        self.assertEqual(list(storage.tag_counts(self.db)), [("food", 1, 1)])
        self.assertEqual(next(storage.project_counts(self.db)), ("home", 1, 1))
