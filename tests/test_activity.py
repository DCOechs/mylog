"""Activity view regressions."""

import io
import os
from unittest.mock import patch

from colorama import Fore
from wcwidth import strip_sequences, width

from mylog import cli, log_store, storage
from mylog.task import parse
from tests.support import DatabaseCase


class TerminalOutput(io.StringIO):
    """Capture colored terminal output."""

    def isatty(self) -> bool:
        """Enable ANSI output."""
        return True


class ActivityTests(DatabaseCase):
    """Check activity filtering, layout and hidden log contents."""

    def view(self, command: str) -> str:
        """Capture a fixed-width terminal view."""
        with (
            patch("shutil.get_terminal_size", return_value=os.terminal_size((64, 20))),
            patch("sys.stdout", new_callable=io.StringIO) as out,
        ):
            cli.dispatch(self.db, command)
            return out.getvalue()

    def test_events(self) -> None:
        """Show both task events and every log type without exposing private bodies."""
        storage.add(self.db, parse("Buy milk"))
        storage.close_task(self.db, 1)
        log_store.save_feedback(self.db, "Ada Lee", "Private feedback")
        log_store.save_protocol(self.db, "work", "Private notes")
        log_store.save_protocol(self.db, None, "Private draft")
        log_store.save_diary(self.db, "Journal " + "界" * 50)
        log_store.save_achievement(self.db, "Finished")
        output = self.view("-a")
        for action in (
            "Open a todo",
            "Close a todo",
            "Log feedback for Ada Lee",
            "Log protocol for project @work",
            "Log protocol for project @none",
            "Log diary entry",
            "Log achievement",
        ):
            self.assertIn(action, output)
        self.assertEqual(output.count("Buy milk"), 2)
        self.assertNotIn("Private", output)
        self.assertIn("Journal", output)
        self.assertIn("…", output)
        self.assertIn("Finished", output)
        self.assertTrue(all(width(line) <= 64 for line in output.splitlines()))

    def test_column_alignment(self) -> None:
        """Align previews beyond the widest action, including wide recipient names."""
        storage.add(self.db, parse("Buy milk"))
        log_store.save_diary(self.db, "Journal")
        log_store.save_feedback(self.db, "李明", "Private")
        lines = self.view("-a").strip("\n").splitlines()
        end = width(next(line for line in lines if "李明" in line))
        for preview in ("Journal", "Buy milk"):
            line = next(line for line in lines if preview in line)
            self.assertEqual(width(line.partition(preview)[0]), end + 2)

    def test_action_colors(self) -> None:
        """Keep action colors out of the preview and preserve plain-text alignment."""
        storage.add(self.db, parse("Buy milk"))
        log_store.save_feedback(self.db, "Ada", "Thanks")
        plain = self.view("-a")
        with patch("io.StringIO", new=TerminalOutput), patch.dict(os.environ, NO_COLOR=""):
            styled = self.view("-a")
        self.assertIn(Fore.LIGHTBLUE_EX + "Open a todo", styled)
        self.assertIn(Fore.RESET + "  Buy milk", styled)
        self.assertIn(Fore.LIGHTMAGENTA_EX + "Log feedback for Ada", styled)
        self.assertEqual(strip_sequences(styled), plain)

    def test_window(self) -> None:
        """Filter each timestamp independently using inclusive local calendar days."""
        self.assertIn("No matching", self.view("-a"))
        storage.add(self.db, parse("Old task"))
        storage.close_task(self.db, 1)
        with self.db:
            self.db.execute("""
                UPDATE tasks SET
                    open_time = datetime('now','localtime','start of day','-20 days','utc'),
                    close_time = datetime('now','localtime','start of day','-19 days','utc')
            """)
        output = self.view("-a --20")
        self.assertIn("Close a todo", output)
        self.assertNotIn("Open a todo", output)
        self.assertIn("No matching", self.view("-a --1"))
        output = self.view("-a")
        self.assertLess(output.index("Close a todo"), output.index("Open a todo"))
        for command in ("-a --0", "-a --20 --30", "-a extra"):
            with self.assertRaises(ValueError):
                self.view(command)
