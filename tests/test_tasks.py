"""Todo management and display regressions."""

import io
import sqlite3
from datetime import date
from unittest.mock import patch

from mylog import cli, display, schema, storage
from mylog.task import parse
from tests.support import DatabaseCase


class TasksTest(DatabaseCase):
    """Exercise todo commands against an isolated database."""

    def test_clear(self) -> None:
        """Clear the screen without changing saved tasks."""
        storage.add(self.db, parse("Tea"))
        with patch.object(cli, "clear") as clear:
            cli.dispatch(self.db, "-clear")
        clear.assert_called_once_with()
        self.assertEqual([task.text for _, task in storage.tasks(self.db, parse(""))], ["Tea"])

    def test_filters(self) -> None:
        """Require every supplied filter to match."""
        storage.add(self.db, parse("Milk @Home #food #Food #weekend !2"))
        storage.add(self.db, parse("Tea @home #food"))
        for query, expected in [
            ("@home #food", ["Milk", "Tea"]),
            ("#food #weekend !2", ["Milk"]),
            ("!0", ["Tea"]),
            ("@work", []),
            ("#weekend !3", []),
        ]:
            rows = storage.tasks(self.db, parse(query))
            self.assertEqual([task.text for _, task in rows], expected)
        self.assertEqual(storage.suggestions(self.db, "#"), ["#food", "#weekend"])

    def test_invalid_input(self) -> None:
        """Reject missing titles and conflicting metadata."""
        for line in ["@home", "Task @a @b", "Task !4", "Task !1 !2"]:
            with self.assertRaises(ValueError):
                storage.add(self.db, parse(line))

    def test_project_migration(self) -> None:
        """Upgrade existing projects once and preserve subsequent closures."""
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE projects (id INTEGER PRIMARY KEY, name TEXT UNIQUE)")
        db.execute("INSERT INTO projects(name) VALUES ('home')")
        db.commit()
        schema.initialize(db)
        storage.close_project(db, "home")
        schema.initialize(db)
        self.assertEqual(list(storage.project_counts(db, status="closed")), [("home", 0, 0)])

    def test_close_project(self) -> None:
        """Filter projects independently of todo completion and tag summaries."""
        storage.add(self.db, parse("Milk @home #food !!2020-01-01"))
        storage.add(self.db, parse("Tea @work"))
        with patch("sys.stdout", new_callable=io.StringIO) as out:
            cli.dispatch(self.db, "-pc")
            self.assertIn("No closed projects", out.getvalue())
            cli.dispatch(self.db, "-c @Home")
        self.assertEqual(len(list(storage.tasks(self.db))), 2)
        self.assertEqual(list(storage.tag_counts(self.db)), [("food", 1, 1)])
        for command in ("-p", "-pc", "-pa", "-pat", "-paw", "-pmc"):
            with (
                self.subTest(command=command),
                patch("sys.stdout", new_callable=io.StringIO) as out,
            ):
                cli.dispatch(self.db, command)
                self.assertEqual("@home" in out.getvalue(), command != "-p")
                self.assertEqual("@work" in out.getvalue(), "c" not in command)
                self.assertEqual("@none" in out.getvalue(), "c" not in command)
                if "a" in command or "c" in command:
                    self.assertIn("0 / 1", out.getvalue())
        for command in ("-pac", "-ta", "-tc", "-c @none", "-c @missing", "-c @home"):
            with self.subTest(command=command), self.assertRaises(ValueError):
                cli.dispatch(self.db, command)

    def test_close(self) -> None:
        """Preserve the closure timestamp and hide the completed todo."""
        storage.add(self.db, parse("Milk @home #food !2"))
        self.assertTrue(storage.close_task(self.db, 1))
        self.assertFalse(list(storage.tasks(self.db)))
        self.assertTrue(next(self.db.execute("SELECT close_time FROM tasks"))[0])

    def test_edit(self) -> None:
        """Update only the selected todo and its tag links."""
        self.enterContext(patch("sys.stdout", new_callable=io.StringIO))
        storage.add(self.db, parse("Milk @home #food !2"))
        storage.add(self.db, parse("Tea @work #old !1"))
        answers = ["@office", "!3", "#new, #food", "old new"]
        with (
            patch.object(cli, "read", side_effect=answers) as read,
            patch("builtins.print") as output,
        ):
            cli.edit(self.db, *cli.select_task(self.db, "Tea @work"))
        output.assert_any_call("Current tags: #old, #new, #food")
        self.assertEqual(read.call_args.args[1], "Remove tags? ")
        self.assertEqual(cli.select_task(self.db, "Tea @office")[1], parse("Tea @office #food !3"))
        self.assertEqual(cli.select_task(self.db, "Milk @home")[1], parse("Milk @home #food !2"))

    def test_skip_and_clear(self) -> None:
        """Clear project and priority while retaining tags."""
        storage.add(self.db, parse("Milk @home #food !2"))
        with patch.object(cli, "read", side_effect=["none", "!0", "", ""]), patch("builtins.print"):
            cli.edit(self.db, *cli.select_task(self.db, "Milk"))
        self.assertEqual(cli.select_task(self.db, "Milk")[1].metadata(), "#food")

    def test_interrupted_edit(self) -> None:
        """Leave the database unchanged after interrupted input."""
        task = parse("Milk @home #food !2")
        storage.add(self.db, task)
        with (
            patch.object(cli, "read", side_effect=["@work", "!1", "#new", EOFError]),
            patch("builtins.print"),
            self.assertRaises(EOFError),
        ):
            cli.edit(self.db, *cli.select_task(self.db, "Milk"))
        self.assertEqual(cli.select_task(self.db, "Milk")[1], task)

    def test_list_modes(self) -> None:
        """Check flags in different orders with combined filters."""
        for line in (
            "Tea @home #food",
            "Cake @home #food !2",
            "Milk @home #food !3",
            "Bread @work #food !3",
            "Soap @home #bath !2",
        ):
            storage.add(self.db, parse(line))
        storage.close_task(self.db, 2)
        storage.close_task(self.db, 5)
        tea = "    [ ] Tea   @home  #food  !0"
        milk = "    [ ] Milk  @home  #food  !3"
        cases = {
            "-s": ["    [ ] Tea", "    [ ] Milk"],
            "-sv": [tea, milk],
            "-svs": [milk, tea],
            "-ssv": [milk, tea],
            "-ss": ["    [ ] Milk", "    [ ] Tea"],
            "-savs": ["    [x] Cake  @home  #food      0d", "", milk, tea],
            "-ssva": ["    [x] Cake  @home  #food      0d", "", milk, tea],
            "-svsc": ["    [x] Cake  @home  #food  0d"],
            "-sa": ["    [x] Cake", "", "    [ ] Tea", "    [ ] Milk"],
            "-sc": ["    [x] Cake"],
        }
        for command, expected in cases.items():
            with (
                self.subTest(command=command),
                patch("sys.stdout", new_callable=io.StringIO) as out,
            ):
                display.show(self.db, command, "@home #food")
                self.assertEqual(out.getvalue().splitlines(), ["", *expected, ""])
        with patch("sys.stdout", new_callable=io.StringIO) as out:
            display.show(self.db, "-sa", "!2")
            self.assertEqual(out.getvalue().splitlines(), ["", "    [x] Cake", "    [x] Soap", ""])

    def test_duplicate_titles(self) -> None:
        """Enforce uniqueness across open and closed todos."""
        storage.add(self.db, parse("Buy milk @home"))
        for closed in (False, True):
            if closed:
                storage.close_task(self.db, 1)
            with self.assertRaisesRegex(ValueError, "already exists"):
                storage.add(self.db, parse("Buy   milk @work #shopping !3"))
        self.assertEqual(len(list(storage.tasks(self.db, done=None))), 1)

    def test_short_todo_confirmation(self) -> None:
        """Count only title characters and require explicit consent below eight."""
        with patch.object(cli, "read_text", side_effect=["", "n", "y"]) as answer:
            for title in ("Tea", "Coffee"):
                with self.assertRaises(cli.EditCancelled):
                    cli.dispatch(self.db, title + " @shopping #drinks")
            cli.dispatch(self.db, "Buy tea @home")
            cli.dispatch(self.db, "Buy milk")
            self.assertEqual(answer.call_count, 3)
        self.assertEqual(
            self.db.execute("SELECT text FROM tasks ORDER BY id").fetchall(),
            [("Buy tea",), ("Buy milk",)],
        )

    def test_closed_window(self) -> None:
        """Filter by local closure date while retaining open tasks in all mode."""
        storage.add(self.db, parse("Open @work"))
        for title, age in [("Today", 0), ("Recent", 29), ("Older", 30)]:
            with self.db:
                self.db.execute(
                    """INSERT INTO tasks(text, done, open_time, close_time)
                       VALUES (?, 1, datetime('now', '-60 days'),
                           datetime('now', 'localtime', 'start of day', '+12 hours', ?, 'utc'))""",
                    (title, f"-{age} days"),
                )
        for command, args, expected in [
            ("-sc", "--1", ["Today"]),
            ("-svcs", "--30", ["Today", "Recent"]),
            ("-sasv", "--30", ["Today", "Recent", "Open"]),
            ("-sa", "--30 @work", ["Open"]),
            ("-sc", "", ["Today", "Recent", "Older"]),
        ]:
            with (
                self.subTest(command=command),
                patch("sys.stdout", new_callable=io.StringIO) as out,
            ):
                display.show(self.db, command, args)
                self.assertEqual(
                    [
                        line.partition("] ")[2].split()[0]
                        for line in out.getvalue().splitlines()
                        if line.strip()
                    ],
                    expected,
                )
        for command, args in [("-s", "--7"), ("-sa", "--0"), ("-sc", "--7 --30")]:
            with self.assertRaises(ValueError):
                display.show(self.db, command, args)

    def test_unknown_commands(self) -> None:
        """Keep invalid commands out of the todo list."""
        lines = ["-sbs", "-oops @home", "-", "-q extra", "Tea", "-q"]
        with (
            patch.object(cli, "read", side_effect=lines),
            patch.object(cli, "read_text", return_value="yes"),
            patch("builtins.print"),
        ):
            cli.main()
        self.assertEqual([task.text for _, task in storage.tasks(self.db)], ["Tea"])

    def test_duplicate_migration(self) -> None:
        """Preserve existing suffixed titles when resolving duplicates."""
        self.db.execute("DROP INDEX unique_task_title")
        with self.db:
            self.db.executemany(
                "INSERT INTO tasks(text, done) VALUES (?, ?)",
                [("Tea", 1), ("Tea", 0), ("Tea (1)", 0), ("Tea", 0)],
            )
        with storage.connect() as upgraded:
            self.addCleanup(upgraded.close)
            titles = dict(upgraded.execute("SELECT id, text FROM tasks"))
            self.assertEqual(len(set(titles.values())), 4)
            self.assertEqual(titles[2], "Tea")
            self.assertEqual(titles[3], "Tea (1)")
            with self.assertRaisesRegex(ValueError, "already exists"):
                storage.add(upgraded, parse("Tea"))

    def test_escape_discards_edit_and_returns_to_prompt(self) -> None:
        """Resume command processing after cancelling an edit."""
        task = parse("Milk @home #food !2")
        storage.add(self.db, task)
        lines = ["-e Milk", "@work", "!3", "#new", cli.EditCancelled, "-s", "-q"]
        with patch.object(cli, "read", side_effect=lines) as read, patch("builtins.print"):
            cli.main()
        self.assertEqual(read.call_count, len(lines))
        self.assertEqual(cli.select_task(self.db, "Milk")[1], task)

    def test_invalid_show_options(self) -> None:
        """Reject competing scopes and unsupported flags."""
        for command in ("-sd", "-sdvs", "-sac", "-scvsa", "-sbs", "-vs"):
            with self.subTest(command=command), self.assertRaises(ValueError):
                display.ListMode.from_command(command)

    def test_verbose_columns(self) -> None:
        """Keep columns aligned when fields are absent."""
        for line in (
            "Mathe lernen für die Prüfung morgen @study #hey !2",
            "Milch @home !1",
            "1234567890123456789012345678 #one #two !3",
            "Tea",
        ):
            storage.add(self.db, parse(line))
        storage.close_task(self.db, 1)
        with patch("sys.stdout", new_callable=io.StringIO) as out:
            display.show(self.db, "-sav", "")
            closed, milk, digits, tea = filter(None, out.getvalue().splitlines())
        self.assertIn("Mathe lernen für die Prüfung...", closed)
        self.assertIn("1234567890123456789012345678  ", digits)
        self.assertEqual(closed.index("@"), milk.index("@"))
        self.assertEqual(closed.index("#"), digits.index("#"))
        self.assertNotIn("!", closed)
        self.assertEqual(milk.index("!"), digits.index("!"))
        self.assertTrue(tea.endswith("!0"))
        self.assertEqual(tea.index("!"), milk.index("!"))

    def test_counts(self) -> None:
        """Include empty groups in project and tag summaries."""
        storage.add(self.db, parse("Tea @home #food #drink"))
        storage.add(self.db, parse("Milk @home #food"))
        storage.add(self.db, parse("Book @work #study"))
        storage.close_task(self.db, 1)
        storage.edit(self.db, 3, parse("Book"))
        self.assertEqual(
            list(storage.project_counts(self.db)), [("home", 1, 2), ("work", 0, 0), ("none", 1, 1)]
        )
        self.assertEqual(
            list(storage.tag_counts(self.db)), [("drink", 0, 1), ("food", 1, 2), ("study", 0, 0)]
        )

    def test_due_date_commands(self) -> None:
        """Keep valid deadlines through edits and invalid updates."""
        clock = self.enterContext(patch.object(display, "date", wraps=date))
        clock.today.return_value = date(2026, 12, 18)
        lines = [
            "Buy tea @home #drink !2 !!2026-12-24",
            "-ed 2026-12-25 Buy tea",
            "-ed 2026-02-29 Buy tea",
            "-q",
        ]
        with (
            patch.object(cli, "read", side_effect=lines),
            patch.object(cli, "read_text", return_value="yes"),
            patch("builtins.print"),
        ):
            cli.main()
        task_id, task = cli.select_task(self.db, "Buy tea")
        self.assertEqual(task.due_date, "2026-12-25")
        storage.edit(self.db, task_id, task)
        for command, expected in {
            "-s": "Buy tea",
            "-sv": "Buy tea  @home  #drink  !2  7d",
            "-svs": "Buy tea  @home  #drink  !2  7d",
        }.items():
            with patch("sys.stdout", new_callable=io.StringIO) as out:
                display.show(self.db, command, "@home")
                self.assertEqual(out.getvalue().strip(), "[ ] " + expected)

    def test_invalid_due_date(self) -> None:
        """Reject invalid dates and duplicate deadlines."""
        for value in ("2026-02-30", "20261224", "2026-1-2", "2026-12-24 !!2026-12-25"):
            with self.assertRaises(ValueError):
                parse("Tea !!" + value)

    def test_calendar_countdown(self) -> None:
        """Cover leap years and short months."""
        for start, end, expected in [
            ("2026-01-10", "2027-03-14", "1y 2m 4d"),
            ("2024-01-31", "2024-02-29", "1m"),
            ("2024-02-29", "2025-02-28", "1y"),
            ("2026-01-31", "2026-03-01", "1m 1d"),
            ("2026-12-18", "2026-12-18", "today"),
            ("2026-12-18", "2026-12-15", "3d overdue"),
        ]:
            with self.subTest(start=start, end=end):
                task = parse(f"Test !!{end}")
                values = display.aligned_times([task], date.fromisoformat(start))
                self.assertEqual(values[0], expected)

    def test_deadline_then_priority(self) -> None:
        """Order deadlines before priority and undated tasks last."""
        for line in (
            "Later !3 !!2027-01-01",
            "Undated !3",
            "Low !3 !!2026-12-24",
            "High !1 !!2026-12-24",
            "First !!2026-12-23",
        ):
            storage.add(self.db, parse(line))
        with patch("sys.stdout", new_callable=io.StringIO) as out:
            display.show(self.db, "-ss", "")
        self.assertEqual(
            [line.split()[-1] for line in out.getvalue().splitlines() if line],
            ["First", "High", "Low", "Later", "Undated"],
        )

    def test_countdown_alignment(self) -> None:
        """Reserve space for missing calendar units."""
        dates = ["2038-11-15", "2027-03-05", "2026-01-07", "2025-12-29", "2026-01-01"]
        tasks = [parse(f"Test !!{day}") for day in dates]
        values = display.aligned_times(tasks, date(2026, 1, 1))
        self.assertEqual(
            values,
            ["12y 10m 14d", " 1y  2m  4d", "         6d", "         3d overdue", "      today"],
        )

    def test_completion_bars(self) -> None:
        """Reserve a full bar for fully completed groups."""
        with patch("sys.stdout", new_callable=io.StringIO):
            for opened, total, filled in [(0, 0, 0), (3, 3, 0), (1, 3, 6), (0, 1, 9), (1, 100, 8)]:
                self.assertEqual(
                    display.progress_bar(opened, total), "█" * filled + "░" * (9 - filled)
                )

    def test_unassigned_and_count_spacing(self) -> None:
        """Separate progress rows and include unassigned todos."""
        storage.add(self.db, parse("Tea @none #drink"))
        storage.add(self.db, parse("Milk #food"))
        storage.add(self.db, parse("Book @study"))
        storage.close_task(self.db, 1)
        self.assertEqual(list(storage.project_counts(self.db))[-1], ("none", 1, 2))
        self.assertEqual(
            [task.text for _, task in storage.tasks(self.db, parse("@none"))], ["Milk"]
        )
        for command in ("-t", "-p"):
            with patch("sys.stdout", new_callable=io.StringIO) as out:
                display.show_counts(self.db, command)
                self.assertEqual(out.getvalue().strip().count("\n\n"), 1)

    def test_completion_summary(self) -> None:
        """Compare closed counts with rounded percentages."""
        for name in ("Tea", "Milk", "Juice"):
            storage.add(self.db, parse(f"{name} @home #drink"))
        storage.close_task(self.db, 1)
        storage.close_task(self.db, 2)
        for command in ("-t", "-p"):
            with patch("sys.stdout", new_callable=io.StringIO) as out:
                display.show_counts(self.db, command)
                self.assertIn("2 / 3  ██████░░░   67%", out.getvalue())
                if command == "-p":
                    self.assertIn("@none  0 / 0  ░░░░░░░░░    0%", out.getvalue())

    def test_closed_durations(self) -> None:
        """Show elapsed time even without a deadline."""
        for line in ("A !!2020-01-01", "B", "C !!2020-01-01"):
            storage.add(self.db, parse(line))
        with self.db:
            self.db.execute("""
                UPDATE tasks SET done=1, open_time='2024-01-10 12:00:00',
                    close_time=CASE WHEN text='A' THEN '2025-03-14 12:00:00'
                                    ELSE '2024-01-10 12:00:00' END
            """)
        with patch("sys.stdout", new_callable=io.StringIO) as out:
            display.show(self.db, "-scv", "")
            self.assertEqual(
                out.getvalue().splitlines(),
                ["", "    [x] A  1y 2m 4d", "    [x] B        0d", "    [x] C        0d", ""],
            )
        with patch("sys.stdout", new_callable=io.StringIO) as out:
            display.show(self.db, "-sc", "")
            self.assertNotIn("0d", out.getvalue())

    def test_priority_upgrade_runs_once(self) -> None:
        """Preserve priority meaning across repeated launches."""
        for priority in range(4):
            storage.add(self.db, parse(f"Task {priority} !{priority}"))
        storage.close_task(self.db, 1 + 3)
        self.db.execute("PRAGMA user_version = 0")
        for _ in range(2):
            db = storage.connect()
            self.addCleanup(db.close)
            rows = db.execute("SELECT priority FROM tasks ORDER BY id")
            self.assertEqual([row[0] for row in rows], [0, 3, 2, 1])

    def test_open_summary_groups(self) -> None:
        """Filter groups after applying the deadline cutoff and keep full counts."""
        storage.add(self.db, parse("First @home #food"))
        storage.add(self.db, parse("Second @home #food"))
        storage.add(self.db, parse("Third @work #done"))
        storage.close_task(self.db, 2)
        storage.close_task(self.db, 3)
        for command, shown, hidden in [("-po", "@home", "@work"), ("-to", "#food", "#done")]:
            with patch("sys.stdout", new_callable=io.StringIO) as out:
                cli.dispatch(self.db, command)
                self.assertIn(shown, out.getvalue())
                self.assertIn("1 / 2", out.getvalue())
                self.assertNotIn(hidden, out.getvalue())
                self.assertNotIn("@none", out.getvalue())
        storage.close_project(self.db, "home")
        for command in ("-pao", "-poc"):
            with patch("sys.stdout", new_callable=io.StringIO) as out:
                cli.dispatch(self.db, command)
                self.assertIn("@home", out.getvalue())
        for command in ("-po", "-paot", "-two"):
            with patch("sys.stdout", new_callable=io.StringIO) as out:
                cli.dispatch(self.db, command)
                self.assertIn("No matching", out.getvalue())

    def test_summary_periods(self) -> None:
        """Apply the same deadline cutoff to both counts."""
        clock = self.enterContext(patch.object(display, "date", wraps=date))
        clock.today.return_value = date(2026, 12, 18)
        for day in (
            "2026-12-17",
            "2026-12-18",
            "2026-12-20",
            "2026-12-21",
            "2026-12-31",
            "2027-01-01",
        ):
            storage.add(self.db, parse(f"Task {day} @home #food !!{day}"))
        storage.add(self.db, parse("Undated @home #food"))
        storage.add(self.db, parse("Other !!2026-12-20"))
        for task_id in (1, 3, 5, 6, 7):
            storage.close_task(self.db, task_id)
        for prefix in ("-p", "-t"):
            for period, counts in [("t", "1 / 2"), ("w", "2 / 3"), ("m", "3 / 5"), ("", "5 / 7")]:
                with (
                    self.subTest(command=prefix + period),
                    patch("sys.stdout", new_callable=io.StringIO) as out,
                ):
                    display.show_counts(self.db, prefix + period)
                    self.assertIn(counts, out.getvalue())
        self.assertEqual(list(storage.project_counts(self.db, "2026-12-18"))[-1], ("none", 0, 0))
        self.assertEqual(list(storage.project_counts(self.db, "2026-12-20"))[-1], ("none", 1, 1))

    def test_summary_boundaries(self) -> None:
        """Include Sundays, year changes and leap days."""
        self.assertEqual(display.summary_cutoff("w", date(2026, 12, 20)), "2026-12-20")
        self.assertEqual(display.summary_cutoff("w", date(2026, 12, 31)), "2027-01-03")
        self.assertEqual(display.summary_cutoff("m", date(2024, 2, 1)), "2024-02-29")
        with self.assertRaises(ValueError):
            display.show_counts(self.db, "-pwm")

    def test_startup_shows_verbose_open_todos(self) -> None:
        """Match the initial view to the verbose list command."""
        storage.add(self.db, parse("Tea @home #food !2 !!2026-12-25"))
        storage.add(self.db, parse("Milk"))
        storage.close_task(self.db, 2)
        with patch("sys.stdout", new_callable=io.StringIO) as expected:
            display.show(self.db, "-sv", "")
        with (
            patch("sys.stdout", new_callable=io.StringIO) as output,
            patch.object(cli, "read", return_value="-q"),
        ):
            cli.main()
        self.assertEqual(output.getvalue(), expected.getvalue())
        self.assertNotIn("Milk", output.getvalue())

    def test_delete_todo(self) -> None:
        """Check cancellation, cascading links and title reuse."""
        storage.add(self.db, parse("Buy milk @home #food"))
        storage.add(self.db, parse("Buy tea @home #food"))
        storage.close_task(self.db, 1)
        with patch.object(cli, "confirm", return_value=False), patch("builtins.print"):
            cli.delete_todo(self.db, "Buy milk")
        self.assertEqual(storage.task_id_by_title(self.db, "Buy milk"), 1)
        with patch.object(cli, "confirm", return_value=True), patch("builtins.print"):
            with self.assertRaises(ValueError):
                cli.delete_todo(self.db, "Buy")
            cli.delete_todo(self.db, "Buy milk")
            self.assertEqual(self.db.execute("SELECT task_id FROM task_tags").fetchall(), [(2,)])
            self.assertEqual(list(storage.tag_counts(self.db)), [("food", 1, 1)])
            cli.delete_todo(self.db, "Buy tea")
        self.assertEqual(list(storage.tasks(self.db, done=None)), [])
        storage.add(self.db, parse("Buy milk"))

    def test_cancel_preserves_original_task_object(self) -> None:
        """Keep draft edits isolated from the selected object."""
        storage.add(self.db, parse("Tea @home #food !2"))
        task_id, task = cli.select_task(self.db, "Tea")
        with (
            patch.object(cli, "read", side_effect=["@work", "!1", cli.EditCancelled]),
            patch("builtins.print"),
            self.assertRaises(cli.EditCancelled),
        ):
            cli.edit(self.db, task_id, task)
        self.assertEqual(task, parse("Tea @home #food !2"))

    def test_select_exact_title_before_interpreting_metadata(self) -> None:
        """Prefer a literal title containing a project token."""
        storage.add(self.db, parse("Tea @home"))
        self.db.execute("INSERT INTO tasks(text) VALUES ('Tea @home')")
        self.assertEqual(cli.select_task(self.db, "Tea @home")[1].text, "Tea @home")
        self.assertEqual(cli.select_task(self.db, "Tea @HOME")[1].text, "Tea")
        with self.assertRaises(ValueError):
            cli.select_task(self.db, "Tea @other")
