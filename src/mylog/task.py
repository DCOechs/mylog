"""Todo values, inline metadata parsing and matching."""

import re
from dataclasses import dataclass, field
from datetime import date


@dataclass
class Task:
    """A todo or a set of filters parsed from the prompt.

    Attributes
    ----------
    text : str
        Title, empty for a metadata-only filter.
    project : str or None
        Project name without the leading at sign.
    tags : tuple[str, ...]
        Distinct names without hash prefixes.
    done : bool
        Whether the todo is closed.
    priority : int or None
        None leaves the filter unset. Zero explicitly selects unprioritized todos.
    due_date, opened_on, closed_on : str or None
        Local dates in ISO format.
    """

    text: str
    project: str | None = None
    tags: tuple[str, ...] = ()
    priority: int | None = None
    done: bool = False
    due_date: str | None = None
    opened_on: str | None = field(default=None, compare=False)
    closed_on: str | None = field(default=None, compare=False)

    @property
    def project_label(self) -> str:
        """Return the project with its command prefix.

        Returns
        -------
        str
            Prefixed name or an empty string.
        """
        return f"@{self.project}" if self.project else ""

    @property
    def tag_labels(self) -> tuple[str, ...]:
        """Return tags with their command prefixes.

        Returns
        -------
        tuple[str, ...]
            Prefixed tags in stored order.
        """
        return tuple(f"#{tag}" for tag in self.tags)

    def sort_key(self) -> tuple[bool, bool, str | None, int]:
        """Group closed todos first, then sort by deadline and priority.

        Returns
        -------
        tuple[bool, bool, str | None, int]
            Status group, missing deadline flag, date and priority rank.
        """
        return not self.done, self.due_date is None, self.due_date, self.priority or 4

    def metadata(self) -> str:
        """Format assigned project, tags and priority for title matching.

        Returns
        -------
        str
            Space-separated metadata without the deadline.
        """
        parts = [self.project_label] if self.project else []
        parts.extend(self.tag_labels)
        if self.priority:
            parts.append(f"!{self.priority}")
        return " ".join(parts)

    def matches(self, filters: Task) -> bool:
        """Check all specified metadata filters, ignoring the title.

        Parameters
        ----------
        filters : Task
            Required metadata. Unspecified fields are ignored.

        Returns
        -------
        bool
            Whether all requested fields match.
        """
        return (
            (filters.project is None or (self.project or "none") == filters.project)
            and (filters.priority is None or self.priority == filters.priority)
            and (filters.due_date is None or self.due_date == filters.due_date)
            and set(filters.tags).issubset(self.tags)
        )


def parse_date(value: str) -> str:
    """Validate a calendar date in YYYY-MM-DD format.

    Parameters
    ----------
    value : str
        Date string in YYYY-MM-DD format.

    Returns
    -------
    str
        Validated date in the same format.
    """
    try:
        if date.fromisoformat(value).isoformat() == value:
            return value
    except ValueError:
        pass
    raise ValueError("Enter a valid due date in YYYY-MM-DD format.")


def parse(line: str) -> Task:
    """Parse a title and optional inline metadata.

    Parameters
    ----------
    line : str
        Todo or filter text, such as ``Tea @home #food !2``.

    Returns
    -------
    Task
        Parsed fields with case-folded project and tag names.

    Raises
    ------
    ValueError
        If a single-value field is repeated or invalid.
    """
    words, tags = [], []
    project = priority = due_date = None
    for word in line.split():
        if re.fullmatch(r"@[\w-]+", word):
            if project is not None:
                raise ValueError("Choose only one project.")
            project = word[1:].casefold()
        elif re.fullmatch(r"#[\w-]+", word):
            tags.append(word[1:].casefold())
        elif word.startswith("!!"):
            if due_date is not None:
                raise ValueError("Choose only one due date.")
            due_date = parse_date(word[2:])
        elif re.fullmatch(r"![-+]?\d+", word):
            if priority is not None or word not in ("!0", "!1", "!2", "!3"):
                raise ValueError("Choose one priority from !0 to !3.")
            priority = int(word[1:])
        else:
            words.append(word)
    return Task(" ".join(words), project, tuple(dict.fromkeys(tags)), priority, due_date=due_date)
