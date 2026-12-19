"""Markdown export tests."""

from doeclog import log_store, markdown_export
from tests.support import DatabaseCase


class ExportTests(DatabaseCase):
    """Check rendered content and destination safety."""

    def test_months(self) -> None:
        """Group entries under German month names."""
        rows = [("2026-11-20", "Latest"), ("2026-11-01", "Next"), ("2026-03-01", "First")]
        expected = "### November 2026\n\n- Latest\n- Next\n\n### März 2026\n\n- First\n"
        for mode in ("feedback", "achievement"):
            self.assertEqual(markdown_export.render(mode, rows), expected)

    def test_timestamps(self) -> None:
        """Preserve local headings and multiline bodies."""
        rows = [("2026-12-01 09:00:00", "First\n  second"), ("2026-11-01 10:00:00", "Older")]
        expected = (
            "### 2026-12-01 09:00:00\n\nFirst\n  second\n\n### 2026-11-01 10:00:00\n\nOlder\n"
        )
        for mode in ("diary", "protocol"):
            self.assertEqual(markdown_export.render(mode, rows), expected)

    def test_required_filters(self) -> None:
        """Require project and recipient selections where applicable."""
        for mode in ("protocol", "feedback"):
            with self.assertRaises(ValueError):
                markdown_export.select_entries(self.db, mode, [])

    def test_diary(self) -> None:
        """Export only entries matching every diary filter."""
        log_store.save_diary(self.db, "Old @home #food")
        log_store.save_diary(self.db, "New @home #food")
        log_store.save_diary(self.db, "Excluded @work #food")
        log_store.save_diary(self.db, "Missing @home")
        path, count = markdown_export.export(self.db, "diary @home #food")
        self.assertEqual(path, self.home / "autoexport_diary_@home_#food.md")
        self.assertEqual(count, 2)
        text = path.read_text()
        self.assertLess(text.index("New"), text.index("Old"))
        self.assertNotIn("Excluded", text)
        self.assertNotIn("Missing", text)

    def test_feedback_and_protocol(self) -> None:
        """Restrict exports to the named recipient or project."""
        log_store.save_feedback(self.db, "Ada Lovelace", "Great")
        log_store.save_feedback(self.db, "Ada", "Other")
        path, _ = markdown_export.export(self.db, 'feedback "Ada Lovelace"')
        self.assertEqual(path, self.home / "autoexport_feedback_Ada_Lovelace.md")
        self.assertTrue(path.read_text().endswith("- Great\n"))
        log_store.save_protocol(self.db, "home", "First\n  second")
        log_store.save_protocol(self.db, "work", "Other")
        path, _ = markdown_export.export(self.db, "protocol @home")
        self.assertEqual(path, self.home / "autoexport_protocol_home.md")
        self.assertTrue(path.read_text().endswith("First\n  second\n"))

    def test_lookback(self) -> None:
        """Include today and exclude dates outside the requested window."""
        for age in (0, 6, 7):
            self.db.execute(
                """
                INSERT INTO achievements(text, created_at)
                VALUES (?, datetime('now', 'localtime', 'start of day', '+12 hours', ?, 'utc'))
            """,
                (str(age), f"-{age} days"),
            )
        path, count = markdown_export.export(self.db, "achievements --7")
        self.assertEqual(path, self.home / "autoexport_achievements_all.md")
        self.assertEqual(count, 2)
        self.assertNotIn("- 7", path.read_text())

    def test_repeat_export(self) -> None:
        """Replace existing files only after confirmation."""
        log_store.save_diary(self.db, "First")
        path, _ = markdown_export.export(self.db, "diary")
        self.assertEqual(path, self.home / "autoexport_diary_all.md")
        log_store.save_diary(self.db, "Second")
        with self.assertRaises(ValueError):
            markdown_export.export(self.db, "diary", confirm_replace=lambda p: False)
        self.assertNotIn("Second", path.read_text())
        markdown_export.export(self.db, "diary", confirm_replace=lambda p: True)
        self.assertIn("Second", path.read_text())

    def test_recipient_cannot_change_directory(self) -> None:
        """Keep recipient-derived filenames inside the home directory."""
        log_store.save_feedback(self.db, "../Ada/Test", "Hello")
        path, _ = markdown_export.export(self.db, "feedback ../Ada/Test")
        self.assertEqual(path.parent, self.home)
