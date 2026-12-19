"""Prompt cancellation tests."""

import unittest
from unittest.mock import Mock

from sqlcipher3 import Connection

from doeclog.edit_input import EditCancelled, read_field
from tests.support import keyboard_input


class EscapeTest(unittest.TestCase):
    """Exercise Escape with real key sequences."""

    def test_escape_with_partial_input(self) -> None:
        """Cancel a partially edited field after moving the cursor."""
        with keyboard_input("@work\x1b[D\x1b"), self.assertRaises(EditCancelled):
            read_field(Mock(spec=Connection), "Change project? ")
