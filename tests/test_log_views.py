"""Terminal log display tests."""

import io
import os
from unittest.mock import patch

from mylog import log_store, log_views
from tests.support import DatabaseCase


class LogViewTests(DatabaseCase):
    """Check log selection, paging and wrapping."""

    def view(self, command: str, args: str = "") -> str:
        """Capture the text printed by a log command."""
        with patch("sys.stdout", new_callable=io.StringIO) as out:
            log_views.show(self.db, command, args)
            return out.getvalue()

    def test_feedback_and_achievements(self) -> None:
        """Show newest entries first and respect recipient boundaries."""
        log_store.save_feedback(self.db, "Ada Lovelace", "First")
        log_store.save_feedback(self.db, "Ada", "Other")
        log_store.save_feedback(self.db, "Ada Lovelace", "Second")
        output = self.view("-vf", "Ada Lovelace")
        self.assertNotIn("Other", output)
        self.assertLess(output.index("Second"), output.index("First"))
        log_store.save_achievement(self.db, "First")
        log_store.save_achievement(self.db, "Second")
        output = self.view("-va")
        self.assertLess(output.index("Second"), output.index("First"))

    def test_wrapping(self) -> None:
        """Align continuation lines under their text column."""
        with (
            patch("shutil.get_terminal_size", return_value=os.terminal_size((28, 20))),
            patch("sys.stdout", new_callable=io.StringIO) as out,
        ):
            log_views.print_entry("2026-12-18", "Hello world\nNext")
        self.assertEqual(
            out.getvalue().splitlines(),
            ["    2026-12-18    Hello", " " * 18 + "world", " " * 18 + "Next"],
        )

    def test_protocol_escape(self) -> None:
        """Stop paging without printing the next protocol."""
        log_store.save_protocol(self.db, "home", "Older")
        log_store.save_protocol(self.db, "home", "Latest\nNotes")
        log_store.save_protocol(self.db, None, "Unassigned")
        with patch.object(log_views, "advance", return_value=False):
            output = self.view("-vp", "@home")
        self.assertIn("Latest", output)
        self.assertIn("Notes", output)
        self.assertNotIn("Older", output)
        self.assertNotIn("Unassigned", output)
        self.assertIn("Unassigned", self.view("-vp", "@none"))

    def test_diary_filters_and_end(self) -> None:
        """Stop paging after the oldest matching entry."""
        for text in ("Old @home #fun", "Other @work #fun", "Miss @home", "New @home #fun"):
            log_store.save_diary(self.db, text)
        with patch.object(log_views, "advance", return_value=True) as advance:
            output = self.view("-vd", "#fun @home")
            advance.assert_called_once()
        self.assertLess(output.index("New"), output.index("Old"))
        self.assertNotIn("Other", output)
        self.assertNotIn("Miss", output)

    def test_invalid_args_and_empty(self) -> None:
        """Distinguish invalid arguments from an empty selection."""
        for command, args in [("-vf", ""), ("-vp", ""), ("-vd", "oops"), ("-va", "oops")]:
            with self.assertRaises(ValueError):
                self.view(command, args)
        self.assertIn("No matching entries", self.view("-vd"))

    def test_calendar_window(self) -> None:
        """Include day 29 and exclude day 30 across all four views."""
        for age, text in [(30, "Outside"), (29, "Inside")]:
            log_store.save_feedback(self.db, "Ada Lovelace", text)
            log_store.save_protocol(self.db, "work", text)
            log_store.save_achievement(self.db, text)
            log_store.save_diary(self.db, text + " @work #fun")
            for table in ("feedback", "protocols", "achievements", "diary"):
                self.db.execute(
                    f"""UPDATE {table} SET created_at =
                        datetime('now', 'localtime', 'start of day', '+12 hours', ?, 'utc')
                        WHERE text LIKE ?""",
                    (f"-{age} days", text + "%"),
                )
        for command, args in [
            ("-vf", "Ada Lovelace --30"),
            ("-vp", "@work --30"),
            ("-va", "--30"),
            ("-vd", "@work #fun --30"),
        ]:
            with self.subTest(command=command), patch.object(log_views, "advance", return_value=True):
                output = self.view(command, args)
                self.assertIn("Inside", output)
                self.assertNotIn("Outside", output)

    def test_invalid_windows(self) -> None:
        """Reject zero, malformed and repeated day counts."""
        for args in ("--0", "--abc", "--7 --30"):
            with self.assertRaises(ValueError):
                self.view("-vd", args)
