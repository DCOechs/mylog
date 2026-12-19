"""One-shot logging prompts. No writes until the entire entry is ready."""

import re

from colorama import Fore
from prompt_toolkit.completion import Completer, WordCompleter
from sqlcipher3 import Connection

from . import log_store, storage
from .display import color
from .edit_input import EditCancelled, MetadataCompleter, read_text

MODES = ("feedback", "protocol", "diary", "achievement")


def read_entry(
    prompt: str,
    completer: Completer | None = None,
    *,
    protocol: bool = False,
    default: str | None = None,
) -> str:
    """Read a nonempty log entry, preserving protocol indentation.

    Parameters
    ----------
    prompt : str
        Text before the input cursor.
    completer : Completer | None
        Tab suggestion provider.
    protocol : bool
        Allow multiple lines until a standalone quit marker.
    default : str | None
        Value for blank input. Without a default, blank input cancels.

    Returns
    -------
    str
        Nonempty input with protocol line breaks preserved.
    """
    print()
    text = read_text(color(prompt, Fore.CYAN), completer, protocol=protocol)
    if default is not None and not text.strip():
        return default
    if not text.strip() or "\x1b" in text:
        raise EditCancelled
    return text if protocol else text.strip()


def record_diary(db: Connection, *, idea: bool = False) -> None:
    """Prompt for a diary entry and optionally append the idea tag."""
    text = read_entry("Diary> ", MetadataCompleter(db, ("@", "#")))
    log_store.save_diary(db, text, idea=idea)


def record(db: Connection, mode: str) -> None:
    """Collect and save one complete log entry.

    Parameters
    ----------
    db : Connection
        Open database connection.
    mode : str
        Log category.
    """
    if mode not in MODES:
        raise ValueError("Choose -log " + ", ".join(MODES) + ".")
    if mode == "diary":
        record_diary(db)
    elif mode == "achievement":
        text = read_entry("Achievement> ", MetadataCompleter(db, ("#",)))
        log_store.save_achievement(db, text)
    elif mode == "feedback":
        names = WordCompleter(log_store.recipients(db), ignore_case=True, sentence=True)
        recipient = read_entry("Feedback for? ", names)
        text = read_entry("Feedback> ")
        log_store.save_feedback(db, recipient, text)
    elif mode == "protocol":
        projects = WordCompleter(storage.suggestions(db, "@"), ignore_case=True)
        project = read_entry("Project (@name or Enter for none)? ", projects, default="none")
        if not re.fullmatch(r"@?[\w-]+", project):
            raise ValueError("Enter a project name or none.")
        print()
        enter = color("Enter", Fore.YELLOW)
        save = color(r"\quit", Fore.GREEN)
        escape = color("Esc", Fore.YELLOW)
        print(f"{enter} adds a line. Type {save} on its own line to save. {escape} cancels.")
        text = read_entry("Protocol> ", protocol=True)
        log_store.save_protocol(db, project.removeprefix("@").casefold(), text)
