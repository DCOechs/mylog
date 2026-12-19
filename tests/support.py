"""Isolated test databases and home directories."""

import tempfile
import unittest
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from doeclog import storage


class DatabaseCase(unittest.TestCase):
    """Provide an encrypted database in a disposable home directory."""

    def setUp(self) -> None:
        """Prepare isolated test state."""
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch("doeclog.database.getpass", return_value="test password"))
        with patch("builtins.print"):
            self.db = storage.connect()
        self.addCleanup(self.db.close)


@contextmanager
def keyboard_input(keys: str) -> Generator[None]:
    """Send keystrokes to a prompt without an interactive terminal."""
    with (
        patch("sys.stdin.isatty", return_value=True),
        patch("sys.stdout.isatty", return_value=True),
        create_pipe_input() as keyboard,
        create_app_session(input=keyboard, output=DummyOutput()),
    ):
        keyboard.send_text(keys)
        yield
