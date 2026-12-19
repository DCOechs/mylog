"""Main prompt completion tests."""

from prompt_toolkit.completion import CompleteEvent
from prompt_toolkit.document import Document

from mylog import log_store, logs, markdown_export, storage
from mylog.edit_input import MainCompleter
from mylog.task import parse
from tests.support import DatabaseCase


class MainCompletionTests(DatabaseCase):
    """Check replacement text for command-specific completions."""

    def setUp(self) -> None:
        """Prepare isolated test state."""
        super().setUp()
        db = self.db
        storage.add(db, parse("Buy milk @home #food !2"))
        storage.add(db, parse("Buy tea"))
        storage.close_task(db, 2)
        self.completer = MainCompleter(db, logs.MODES)

    def complete(self, line: str) -> list[str]:
        """Apply each suggested replacement to the input line."""
        matches = self.completer.get_completions(Document(line), CompleteEvent())
        return [line[: len(line) + match.start_position] + match.text for match in matches]

    def test_clear(self) -> None:
        """Complete the screen command after its unambiguous prefix."""
        self.assertEqual(self.complete("-cl"), ["-clear"])

    def test_title_only(self) -> None:
        """Complete only open titles for editing and closing."""
        for command in ("-c", "-e", "-ed 2026-12-24"):
            for prefix in ("", " ", " buy m"):
                self.assertEqual(self.complete(command + prefix), [command + " Buy milk"])
        self.assertEqual(self.complete("-ed 2026-02-29 "), [])

    def test_modes_and_metadata(self) -> None:
        """Offer suggestions for the active argument."""
        self.assertEqual(self.complete("-log "), ["-log " + name for name in logs.MODES])
        self.assertEqual(self.complete("-log di"), ["-log diary"])
        self.assertEqual(self.complete("-sv @h"), ["-sv @home"])
        self.assertEqual(self.complete("Dinner #f"), ["Dinner #food"])
        self.assertEqual(self.complete("-s !"), [f"-s !{p}" for p in range(4)])

    def test_feedback_export(self) -> None:
        """Preserve quoting and lookback when completing a recipient."""
        log_store.save_feedback(self.completer.db, "Ada Lovelace", "Great")
        log_store.save_feedback(self.completer.db, "Bob", "Thanks")
        self.assertEqual(len(self.complete("-export feedback ")), 2)
        for args in ("ad", '--7 "Ada L', "--7 Ada Lo"):
            (line,) = self.complete("-export feedback " + args)
            _, names, _ = markdown_export.parse_args(line.removeprefix("-export "))
            self.assertEqual(names, ["Ada Lovelace"])
        self.assertEqual(self.complete("-vf ad"), ["-vf Ada Lovelace"])

    def test_delete_includes_closed(self) -> None:
        """Allow deletion of both open and closed titles."""
        self.assertCountEqual(self.complete("-del Buy "), ["-del Buy milk", "-del Buy tea"])
