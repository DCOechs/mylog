"""Dispatch commands and run the interactive todo session."""

import re
from collections.abc import Iterable
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from colorama import Fore
from prompt_toolkit.history import History, InMemoryHistory
from prompt_toolkit.shortcuts import clear
from sqlcipher3 import Connection

from . import activity, feedback, log_views, logs, markdown_export, storage
from .database import UnlockError
from .display import (
    color,
    label,
    message,
    priority_color,
    project_color,
    show,
    show_counts,
    tag_color,
)
from .edit_input import EditCancelled, MainCompleter, read_field, read_text
from .task import Task, parse, parse_date

PROMPT = "> "


def read(db: Connection, prompt: str = PROMPT, *, history: History | None = None) -> str:
    """Read a command or edit field with the appropriate completer.

    Parameters
    ----------
    db : Connection
        Open database connection.
    prompt : str
        Text before the input cursor.
    history : History | None
        History for this prompt.

    Returns
    -------
    str
        Trimmed input.
    """
    if prompt != PROMPT:
        return read_field(db, prompt)
    return read_text(prompt, MainCompleter(db, logs.MODES), history=history).strip()


def select_task(db: Connection, args: str) -> tuple[int, Task]:
    """Resolve an open todo, giving exact titles precedence over metadata.

    Parameters
    ----------
    db : Connection
        Open mylog database.
    args : str
        Title, optionally followed by filters.

    Returns
    -------
    tuple[int, Task]
        Database ID and matching todo.
    """
    if not args:
        raise ValueError(r"Enter a todo title or press Tab after the command.")
    exact = next(storage.tasks(db, title=args), None)
    if exact:
        return exact
    target = parse(args)
    match = next(storage.tasks(db, target, title=target.text), None)
    if match:
        return match
    raise ValueError("No matching open todo.")


def ask(db: Connection, prompt: str, pattern: str) -> str:
    """Repeat a field prompt until the input is blank or valid.

    Parameters
    ----------
    db : Connection
        Open database connection.
    prompt : str
        Text before the input cursor.
    pattern : str
        Full-match expression for nonempty input.

    Returns
    -------
    str
        Normalized answer or an empty string to skip.
    """
    while True:
        answer = read(db, prompt)
        if not answer or re.fullmatch(pattern, answer):
            return answer.casefold()
        message(color("Invalid value. Try again or press Enter to keep it.", Fore.YELLOW))


def ask_tags(db: Connection, action: str, tags: Iterable[str]) -> list[str]:
    """Show current tags and collect comma- or space-separated names.

    Parameters
    ----------
    db : Connection
        Open database connection.
    action : str
        Tag operation shown in the prompt.
    tags : Iterable[str]
        Tag names before this step.

    Returns
    -------
    list[str]
        Normalized names without the hash prefix.
    """
    current = ", ".join(f"#{tag}" for tag in tags) or "none"
    print()
    print(f"Current tags: {tag_color(current)}")
    answer = ask(db, f"{action}? ", r"#?[\w-]+(?:(?:\s*,\s*|\s+)#?[\w-]+)*")
    return [word.removeprefix("#") for word in answer.replace(",", " ").split()]


def edit(db: Connection, task_id: int, task: Task) -> None:
    """Collect metadata changes on a copy and save after the last prompt.

    Parameters
    ----------
    db : Connection
        Open database connection.
    task_id : int
        Stored todo ID.
    task : Task
        Original todo, left unchanged on cancellation.
    """
    task = replace(task)
    project = task.project_label or "none"
    print()
    print(f"Current project: {project_color(project)}")
    change = ask(db, "Change project? ", r"@[\w-]+|none")
    if change:
        task.project = None if change in ("none", "@none") else change[1:]
    print()
    print(f"Current priority: {priority_color(task.priority)}")
    priority = ask(db, "Change priority? ", r"![0-3]")
    if priority:
        task.priority = int(priority[1:])
    tags = dict.fromkeys(task.tags)
    for tag in ask_tags(db, "Add tags", tags):
        tags[tag] = None
    for tag in ask_tags(db, "Remove tags", tags):
        tags.pop(tag, None)
    task.tags = tuple(tags)
    storage.edit(db, task_id, task)
    message(color("Updated", Fore.GREEN), label(task, styled=True))


def confirm(question: str) -> bool:
    """Return true only for an explicit yes or y.

    Parameters
    ----------
    question : str
        Confirmation text.

    Returns
    -------
    bool
        Whether the user agreed.
    """
    prompt = f"{question} [y/N] "
    answer = read_text(prompt)
    return answer.strip().casefold() in ("y", "yes")


def confirm_replace(path: Path) -> bool:
    """Ask before replacing an existing Markdown file.

    Parameters
    ----------
    path : Path
        Existing export destination.

    Returns
    -------
    bool
        Whether to replace the file.
    """
    return confirm(f"Replace {path}?")


def delete_todo(db: Connection, title: str) -> None:
    """Delete an exact title after confirmation, including closed todos.

    Parameters
    ----------
    db : Connection
        Open database connection.
    title : str
        Exact todo title.
    """
    if not title:
        raise ValueError("Enter a title or press Tab after -del.")
    task_id = storage.task_id_by_title(db, title)
    if not confirm(f'Permanently delete "{title}"?'):
        message(color("Cancelled.", Fore.LIGHTBLACK_EX))
        return
    storage.delete_task(db, task_id)
    message(color("Deleted", Fore.GREEN), title)


def show_help() -> None:
    """Print the command reference."""
    commands = (
        ("-s [filters]", "Show todos. Append a/c for all/closed, s sort, v verbose"),
        ("-p / -t", "Projects / tags. Append t, w or m for today, week or month"),
        ("-po / -to", "Only groups with open todos. Combine o with other flags"),
        ("-pa / -pc", "Show all / closed projects. Combine with t, w or m"),
        ("-c @project", "Close a project and leave its todos unchanged"),
        ("-c TITLE", "Close a todo"),
        ("-del TITLE", "Permanently delete an open or closed todo"),
        ("-e TITLE", "Edit a todo"),
        ("-ed YYYY-MM-DD TITLE", "Set a due date"),
        ("-a [--N]", "Show all activity or the last N days"),
        ("-feedback", "Manage feedback recipients and reminder intervals"),
        ("-idea", "Write a diary entry tagged #idea"),
        ("-log MODE", "Record feedback, protocol, diary or achievement"),
        ("-vf NAME [--N]", "View feedback"),
        ("-va [--N]", "View achievements"),
        ("-vp @project [--N]", "Browse protocols"),
        ("-vd [filters] [--N]", "Browse diary entries"),
        ("-export MODE", "Export Markdown to your home directory"),
        ("-clear", "Clear the terminal screen"),
        ("-help", "Show this list"),
        ("-q", "Quit"),
    )
    print("  --N limits log entries and closed todos (-sc, -sa) to N days including today.")
    print("\nEnter a todo, optionally with @project #tag !1 !!YYYY-MM-DD.\n")
    for command, description in commands:
        print("    " + color(f"{command:<22}", Fore.CYAN) + description)
    print()


def dispatch(db: Connection, line: str) -> None:
    """Execute one command or create a todo.

    Parameters
    ----------
    db : Connection
        Open mylog database.
    line : str
        Nonempty input from the main prompt, excluding the quit command.

    Raises
    ------
    ValueError
        If the command or its arguments are invalid.
    """
    command, _, args = line.partition(" ")
    args = args.strip()
    if line == "-help":
        show_help()
    elif line == "-clear":
        clear()
    elif command == "-a":
        activity.show(db, args)
    elif line == "-feedback":
        feedback.configure(db)
    elif line == "-idea":
        logs.record_diary(db, idea=True)
        message(color("Saved", Fore.GREEN), "idea")
    elif command == "-log":
        logs.record(db, args.casefold())
        message(color("Saved", Fore.GREEN), args)
    elif command == "-export":
        path, count = markdown_export.export(db, args, confirm_replace=confirm_replace)
        message(color("Exported", Fore.GREEN), count, "to", path)
    elif command in log_views.COMMANDS:
        log_views.show(db, command, args)
    elif command.startswith("-s"):
        show(db, command, args)
    elif not args and command.startswith(("-p", "-t")):
        show_counts(db, command)
    elif command == "-del":
        delete_todo(db, args)
    elif command == "-ed":
        date, _, title = args.partition(" ")
        due_date = parse_date(date)
        task_id, task = select_task(db, title.strip())
        storage.set_due_date(db, task_id, due_date)
        message(color("Updated", Fore.GREEN), task.text)
    elif command == "-e":
        edit(db, *select_task(db, args))
    elif command == "-c" and re.fullmatch(r"@[\w-]+", args):
        name = args[1:].casefold()
        storage.close_project(db, name)
        message(color("Closed", Fore.GREEN), project_color("@" + name))
    elif command == "-c":
        task_id, task = select_task(db, args)
        if storage.close_task(db, task_id):
            message(color("Closed", Fore.GREEN), label(task, styled=True))
    elif command.startswith("-"):
        raise ValueError(f"Unknown or invalid command: {command}")
    else:
        task = parse(line)
        if 0 < len(task.text) < 8 and not confirm(f'Add short todo "{task.text}"?'):
            raise EditCancelled
        storage.add(db, task)
        message(color("Added", Fore.GREEN), line)


def run(db: Connection) -> None:
    """Show open todos and process input until the user quits.

    Parameters
    ----------
    db : Connection
        Open database connection.
    """
    feedback.update_reminders(db)
    history = InMemoryHistory()
    show(db, "-sv", "")
    while True:
        try:
            line = read(db, history=history)
            if line == "-q":
                return
            if line:
                dispatch(db, line)
        except EditCancelled:
            message(color("Cancelled.", Fore.LIGHTBLACK_EX))
        except (ValueError, OSError) as error:
            message(color(str(error), Fore.YELLOW))


def main() -> None:
    """Unlock the database and run one terminal session."""
    try:
        with closing(storage.connect()) as db:
            run(db)
    except (UnlockError, OSError) as error:
        raise SystemExit(str(error)) from None
    except EOFError, KeyboardInterrupt:
        print()
