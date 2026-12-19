"""Feedback settings and startup reminders."""

import io
from datetime import date, timedelta
from unittest.mock import patch

from mylog import cli, feedback, log_store, storage
from mylog.edit_input import EditCancelled
from mylog.task import parse
from tests.support import DatabaseCase


class FeedbackTests(DatabaseCase):
    """Exercise setup and reminder cycles with an isolated database."""

    def configure(self, *answers: str | type[EditCancelled]) -> str:
        """Run the settings dialogue and capture its output."""
        with (
            patch.object(feedback, "read_text", side_effect=answers),
            patch("sys.stdout", new_callable=io.StringIO) as output,
        ):
            cli.dispatch(self.db, "-feedback")
            return output.getvalue()

    def test_settings(self) -> None:
        """Include historical recipients and keep settings until changed."""
        log_store.save_feedback(self.db, "Ada", "Thanks")
        output = self.configure("ada", "Ben Lee", "", "", "-1", "abc", "4")
        self.assertIn("Ada  (unspecified)", output)
        self.assertEqual(log_store.recipients(self.db), ["Ada", "Ben Lee"])
        with self.assertRaises(EditCancelled):
            self.configure("Chris", "", "2", EditCancelled)
        self.assertEqual(log_store.recipients(self.db), ["Ada", "Ben Lee"])
        self.assertIn("Ben Lee  (4 days)", self.configure("", "", ""))
        self.configure("", "", "0")
        feedback.update_reminders(self.db)
        self.assertFalse(list(storage.tasks(self.db)))

    def test_startup(self) -> None:
        """Keep one unprioritized reminder through restarts and reopening."""
        self.configure("Ben Lee", "", "2")
        for _ in range(3):
            with (
                patch.object(cli, "read", return_value="-q"),
                patch("sys.stdout", new_callable=io.StringIO) as out,
            ):
                cli.run(self.db)
            self.assertIn("Feedback for Ben Lee", out.getvalue())
            [(task_id, task)] = storage.tasks(self.db)
            self.assertEqual(task.tags, ("feedback",))
            self.assertEqual(task.priority, 0)
            self.assertEqual(task.due_date, date.today().isoformat())
        storage.close_task(self.db, task_id)
        feedback.update_reminders(self.db)
        [(reopened_id, task)] = storage.tasks(self.db)
        self.assertEqual((reopened_id, task.priority, task.closed_on), (task_id, 0, None))
        log_store.save_feedback(self.db, "ben lee", "Great")
        feedback.update_reminders(self.db)
        self.assertFalse(list(storage.tasks(self.db, done=None)))

    def test_legacy_reminder(self) -> None:
        """Backfill the original opening date when there is no feedback history."""
        self.configure("Ada", "", "7")
        storage.add(self.db, parse("Feedback for Ada #feedback !1"))
        with self.db:
            self.db.execute("UPDATE tasks SET open_time = datetime('now', '-4 days')")
        feedback.update_reminders(self.db)
        feedback.update_reminders(self.db)
        [(_, task)] = storage.tasks(self.db)
        self.assertEqual(task.priority, 0)
        self.assertEqual(task.due_date, task.opened_on)
        self.assertLess(task.due_date, date.today().isoformat())

    def test_closed_cleanup(self) -> None:
        """Delete only the named recipient's tagged reminder when feedback is saved."""
        self.configure("Ada", "Ada Lee", "", "1", "1")
        feedback.update_reminders(self.db)
        task_id, _ = cli.select_task(self.db, "Feedback for Ada")
        storage.close_task(self.db, task_id)
        storage.add(self.db, parse("Feedback for Ben #work"))
        log_store.save_feedback(self.db, "Ben", "Thanks")
        log_store.save_feedback(self.db, "Ada", "Thanks")
        feedback.update_reminders(self.db)
        self.assertEqual(
            {task.text for _, task in storage.tasks(self.db, done=None)},
            {"Feedback for Ada Lee", "Feedback for Ben"},
        )
        self.assertFalse(
            self.db.execute(
                "SELECT task_id FROM task_tags WHERE task_id = ?", (task_id,)
            ).fetchall()
        )

    def test_calendar_days(self) -> None:
        """Use inclusive local dates and preserve metadata on existing todos."""
        self.configure("Ada", "Ben", "Cal", "Dan", "", "1", "2", "2", "1")
        with self.db:
            for name, age in [("Ada", 1), ("Ben", 1), ("Cal", 5), ("Dan", 0)]:
                self.db.execute(
                    """
                    INSERT INTO feedback(recipient, text, created_at)
                    VALUES (?, 'Great', datetime('now','localtime','start of day','+12 hours',?,'utc'))
                """,
                    (name, f"-{age} days"),
                )
        storage.add(self.db, parse("Feedback for Ada @work #team !3"))
        feedback.update_reminders(self.db)
        tasks = {task.text: task for _, task in storage.tasks(self.db)}
        self.assertEqual(set(tasks), {"Feedback for Ada", "Feedback for Cal"})
        self.assertEqual(tasks["Feedback for Ada"].priority, 0)
        self.assertEqual(tasks["Feedback for Ada"].due_date, date.today().isoformat())
        self.assertEqual(
            tasks["Feedback for Cal"].due_date, (date.today() - timedelta(days=3)).isoformat()
        )
        self.assertEqual(tasks["Feedback for Ada"].project, "work")
        self.assertEqual(set(tasks["Feedback for Ada"].tags), {"team", "feedback"})
