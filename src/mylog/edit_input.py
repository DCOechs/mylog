"""Terminal input, Escape handling and context-aware completion."""

import re
import shlex
import sys
from collections.abc import Iterator, Sequence

from prompt_toolkit import PromptSession
from prompt_toolkit.completion import CompleteEvent, Completer, Completion
from prompt_toolkit.document import Document
from prompt_toolkit.formatted_text import ANSI
from prompt_toolkit.history import History
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent, merge_key_bindings
from sqlcipher3 import Connection

from . import log_store, storage
from .task import parse_date


class EditCancelled(Exception):
    """Signal Escape or a discarded log draft."""


bindings = KeyBindings()


@bindings.add("escape")
def cancel(event: KeyPressEvent) -> None:
    """Cancel the active prompt without submitting its contents.

    Parameters
    ----------
    event : KeyPressEvent
        Active prompt key event.
    """
    event.app.exit(exception=EditCancelled())


class MetadataCompleter(Completer):
    """Suggest metadata for the final token before the cursor."""

    def __init__(self, db: Connection, markers: tuple[str, ...] = ("@", "#", "!")) -> None:
        """Set the database and supported metadata prefixes.

        Parameters
        ----------
        db : Connection
            Open database connection.
        markers : tuple[str, ...]
            Allowed metadata prefixes.
        """
        self.db = db
        self.markers = markers

    def get_completions(
        self, document: Document, complete_event: CompleteEvent
    ) -> Iterator[Completion]:
        """Yield matching replacements for the current input.

        Parameters
        ----------
        document : Document
            Current input and cursor position.
        complete_event : CompleteEvent
            Completion trigger.

        Yields
        ------
        Completion
            A replacement for the active token.
        """
        token = document.text_before_cursor.rpartition(" ")[2]
        if token.startswith(self.markers):
            for name in storage.suggestions(self.db, token[0]):
                if name.startswith(token.casefold()):
                    yield Completion(name, start_position=-len(token))


def feedback_completions(db: Connection, args: str) -> Iterator[Completion]:
    """Complete an export recipient while preserving the lookback.

    Parameters
    ----------
    db : Connection
        Open database connection.
    args : str
        Partial recipient, optionally preceded by a day limit.

    Yields
    ------
    Completion
        A quoted recipient where necessary.
    """
    args = re.sub(r"^--\d+\s+", "", args.lstrip())
    prefix = args.removeprefix('"').removeprefix("'").casefold()
    for name in log_store.recipients(db):
        if name.casefold().startswith(prefix):
            yield Completion(shlex.quote(name), start_position=-len(args), display=name)


class MainCompleter(MetadataCompleter):
    """Complete titles, log modes, recipients and metadata by command."""

    def __init__(self, db: Connection, modes: Sequence[str]) -> None:
        """Set the database and available logging modes.

        Parameters
        ----------
        db : Connection
            Open database connection.
        modes : Sequence[str]
            Log modes offered by Tab.
        """
        super().__init__(db)
        self.modes = modes

    def get_completions(
        self, document: Document, complete_event: CompleteEvent
    ) -> Iterator[Completion]:
        """Yield matching replacements for the current input.

        Parameters
        ----------
        document : Document
            Current input and cursor position.
        complete_event : CompleteEvent
            Completion trigger.

        Yields
        ------
        Completion
            A replacement for the active token.
        """
        command, space, prefix = document.text_before_cursor.partition(" ")
        if not space and command in ("-cl", "-cle", "-clea"):
            yield Completion("-clear", start_position=-len(command))
            return
        if command not in ("-c", "-e", "-ed", "-del", "-log", "-vf", "-vp", "-export"):
            yield from super().get_completions(document, complete_event)
            return

        if command == "-ed":
            day, space, prefix = prefix.lstrip().partition(" ")
            try:
                parse_date(day)
            except ValueError:
                return

        if command == "-export" and " " in prefix:
            mode, _, args = prefix.partition(" ")
            if mode.casefold() == "feedback":
                yield from feedback_completions(self.db, args)
            else:
                yield from super().get_completions(document, complete_event)
            return
        if command in ("-log", "-export"):
            options = self.modes
        elif command == "-vf":
            options = log_store.recipients(self.db)
        elif command == "-vp":
            options = storage.suggestions(self.db, "@")
        else:
            options = storage.titles(self.db, include_closed=command == "-del")
        for name in options:
            if name.casefold().startswith(prefix.casefold()):
                value = name if space else " " + name
                yield Completion(value, start_position=-len(prefix), display=name)


protocol_bindings = KeyBindings()


@protocol_bindings.add("enter")
def protocol_newline(event: KeyPressEvent) -> None:
    """Insert a newline or submit on a standalone quit marker.

    Parameters
    ----------
    event : KeyPressEvent
        Active prompt key event.
    """
    buffer = event.current_buffer
    if (
        buffer.cursor_position == len(buffer.text)
        and buffer.document.current_line.strip() == r"\quit"
    ):
        event.app.exit(result=buffer.text.rpartition("\n")[0])
    else:
        buffer.insert_text("\n")


def prompt_text(
    prompt: str,
    completer: Completer | None = None,
    *,
    protocol: bool = False,
    history: History | None = None,
) -> str:
    """Run a prompt with Escape handling and optional protocol input.

    Parameters
    ----------
    prompt : str
        Text before the input cursor.
    completer : Completer | None
        Tab suggestion provider.
    protocol : bool
        Allow multiple lines until a standalone quit marker.
    history : History | None
        History for this prompt.

    Returns
    -------
    str
        Submitted input, excluding the protocol terminator.
    """
    keys = merge_key_bindings([bindings, protocol_bindings]) if protocol else bindings
    session = PromptSession(
        key_bindings=keys,
        history=history,
        multiline=protocol,
        completer=completer,
        complete_while_typing=False,
    )
    # Allow escape sequences such as arrow keys to arrive before cancelling.
    session.app.ttimeoutlen = 0.1
    session.app.timeoutlen = 0.1
    return session.prompt(ANSI(prompt) if "\x1b[" in prompt else prompt)


def read_text(
    prompt: str,
    completer: Completer | None = None,
    *,
    protocol: bool = False,
    history: History | None = None,
) -> str:
    """Read from an interactive terminal or a redirected input stream.

    Parameters
    ----------
    prompt : str
        Text displayed before input.
    completer : Completer, optional
        Suggestions for Tab completion.
    protocol : bool
        Collect lines up to a standalone backslash-quit command.
    history : History, optional
        Session history shared by main prompts only.

    Returns
    -------
    str
        Input with embedded line breaks preserved.
    """
    if sys.stdin.isatty() and sys.stdout.isatty():
        return prompt_text(prompt, completer, protocol=protocol, history=history)
    if not protocol:
        return input(prompt)
    lines = []
    while (line := input()).strip() != r"\quit":
        lines.append(line)
    return "\n".join(lines)


def read_field(db: Connection, prompt: str) -> str:
    """Read one interactive field with metadata completion.

    Parameters
    ----------
    db : Connection
        Open database connection.
    prompt : str
        Text before the input cursor.

    Returns
    -------
    str
        Trimmed field value.
    """
    return read_text(prompt, MetadataCompleter(db)).strip()
