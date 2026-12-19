# mylog

Start the interactive prompt with `uv run mylog` or `uv run python -m mylog`.
Uses Python 3.14 and prompt_toolkit. Press Tab for a completion popup at the cursor.
Use Tab or Shift+Tab to cycle through suggestions without printing a list.

- Type `-help` to see the command list.
- Type `-clear` to clear the screen and return to the prompt.
- Type a todo and press Enter to save it.
  For titles shorter than 8 characters, type `y` or `yes` to confirm. Press Enter to cancel.
- Type `-s` to list open todos.
- Type `-e` to edit or `-c` to close, followed by a space and the title.
  Press Tab repeatedly to cycle through matching open todos, then Enter to select.
- Type `-del TITLE` to permanently delete an open or closed todo. Tab completes the title.
  Confirm with `y` or press Enter or Escape to cancel.
- Type `-q` or press Ctrl+D to exit.

Lines starting with `-` are reserved for commands. Unknown commands are rejected.
Titles must be unique across open and closed todos, regardless of metadata.
Title comparison is case-sensitive. On upgrade, duplicate titles gain an ID
suffix, keeping the oldest open copy unchanged (or the oldest closed copy
if all are closed).

Changes are saved immediately in `~/.doeclog.db`.

## Database password

Close older sessions before upgrading. At first launch, enter and confirm
a strong, unique passphrase in the terminal. Store it in your password
manager. There is no password reset or recovery key.

mylog encrypts the local SQLite database with SQLCipher. Existing data
stays unencrypted until setup succeeds. The app checks the encrypted copy
before replacing the original and asks for the password at every launch.
Quit with `-q` when you finish to close the unlocked session.

Markdown exports, previous backups and terminal scrollback remain readable.
Replacing the original file does not securely erase old storage blocks.

## Listing todos

After unlocking, the app automatically runs `-sv` to show open todos with details.
Use `-s` for open titles only. Append any of these letters in any order.
Choose at most one of `a` and `c`.

| Letter | Effect |
| --- | --- |
| `a` | All todos, closed first |
| `c` | Closed todos only |
| `s` | Earliest deadline first, then highest priority. Undated todos come last |
| `v` | Show projects, tags, priorities and countdowns or completion durations |

For example, `-ss` sorts open titles. Both `-savs` and `-ssva` show all
todos with metadata, sorted by deadline and priority within each group.
Every combination accepts filters, such as `-svcs @home #shopping` or `-sa !2`.

With `c` or `a`, add `--N` to limit closed todos by their local closing date.
`-sc --30` shows todos closed today or in the previous 29 days.
`-sav @work --7` shows all open work todos plus those closed in the last
seven days. Omit the day count to include all closing dates.

## Due dates

Add a date with `Buy tea @home !2 !!2026-12-24`. To set or replace the date
of an open todo, enter `-ed 2026-12-25 Buy tea`. Press Tab after the date
and a space to cycle through matching open titles.

Use `-sv` to show countdowns after priority.
For closed todos, verbose mode shows the time from opening to closing in gray, even without a due date. Same-day closures show `0d`.
Countdowns use the local date and calendar months, e.g. `1y 2m 4d`, `today`
or `3d overdue`. Sorting works even when countdowns are hidden.
Verbose lists shorten titles longer than 28 characters. Plain lists show full titles only.

## Projects, tags and priorities

Close a project with `-c @home`. Its todos keep their current status.
Projects start open. Use `-pa` for all projects or `-pc` for closed projects.
Combine either flag with a period, as in `-pat`, `-paw` or `-pcm`.
The unassigned group `@none` cannot be closed and is omitted from `-pc`.

Use `-p` for open projects or `-t` for tags. Each line shows the name and
closed / total counts, a nine-cell completion bar and a rounded percentage.
Rows with zero total todos appear in gray. The `@none` label turns yellow
when any todos lack a project. Use `-s @none` to list them or `-sa @none`
to include closed todos. The name `@none` is reserved for unassigned todos.

Add `o` to show only groups with at least one open todo. Use `-po` for
open projects, `-pao` for all project statuses or `-to` for tags. With a
period, only open todos due by the cutoff qualify. For example, `-tow`
shows tags with open todos due by Sunday. Counts still include closed todos.

| Due through | Projects | Tags |
| --- | --- | --- |
| Today | `-pt` | `-tt` |
| Sunday of this week | `-pw` | `-tw` |
| Last day of this month | `-pm` | `-tm` |

Both counts use the due date, including overdue todos and the cutoff day.
Undated todos count only in the unfiltered `-p` and `-t` summaries.

```text
> Buy milk @home #shopping #weekend !2
> Buy tea @work #shopping
> -s #shopping
> -s @home #shopping #weekend !2
> -c Buy milk @home
```

Add one optional project, any number of tags and one optional priority as
space-separated words. Names accept letters, digits, underscores and hyphens.
Projects and tags are created on first use and are case-insensitive.
Use `!1` for high, `!2` for medium, `!3` for low or `!0` for no priority (default).
Verbose lists show priority, including `!0`, only for open todos. For equal deadlines,
tasks sort in the order `!1`, `!2`, `!3`, `!0`.

All filters must match. Press Tab after `@`, `#` or `!` to see options while
adding or filtering. With `-c` and `-e`, Tab completes only the title.

## Editing a todo

```text
> -e Buy milk
Current project: @home
Change project? @work

Current priority: !2
Change priority? !3

Current tags: #shopping, #weekend
Add tags? #office

Current tags: #shopping, #weekend, #office
Remove tags? #weekend
```

Press Escape at any edit question to discard the entire edit and return to the main prompt.
Press Enter to skip any question. Use `none` to clear the project or `!0`
to clear the priority. Separate tags with spaces or commas. The leading
`#` is optional during editing. Changes are saved after the last answer.

## Logging

Type `-log ` and press Tab to cycle through modes. Press Escape at any
log prompt to discard the draft. Saving or cancelling returns to todo input.

| Command | Entry |
| --- | --- |
| `-idea` | Write a diary entry with `#idea` added automatically. View ideas with `-vd #idea`. |
| `-log diary` | Write one line. Mentions such as `@home` and `#weekend` anywhere in the text link the entire entry to those projects and tags. |
| `-log achievement` | Write one line, optionally ending with tags such as `#study #exam`. |
| `-log feedback` | Enter a recipient, then one line of feedback. Tab suggests previously saved recipients. |
| `-log protocol` | Enter a project such as `@home`, or press Enter for `none`. In the protocol, Enter adds a line. Type `\quit` on its own line and press Enter to save. |

Diary text retains its mentions. Priorities and deadlines have no special
meaning in logs. New projects and tags are shared with todos, but log entries
do not count toward todo totals. Logs are timestamped in UTC and stored
in the same encrypted local database.

## Feedback reminders

Run `-feedback` to list recipients and their intervals. Add one name per
prompt, then press Enter on a blank line to review everyone. For each
recipient, enter a number of days, press Enter to keep the current value,
or enter `0` to disable reminders (the default). Esc discards the whole edit.

On startup, mylog checks local calendar days. With an interval of `1`,
feedback must have been logged today. With `2`, yesterday also counts.
On the first day feedback is due or any day after, mylog creates or reopens
`Feedback for Ada #feedback` at priority 0. The due date is the last feedback
date plus the interval. For example, feedback on December 1 with a 7-day
interval is due December 8 and one day overdue on December 9. Without prior
feedback, the first reminder date is the due date. Restarting mylog leaves
the deadline and priority unchanged. Use `-sv #feedback` to see overdue time.

Saving feedback with `-log feedback` deletes the recipient's matching
`#feedback` todo, open or closed. Disabling reminders stops future checks
and leaves existing todos in place.

## Activity

Use `-a` for all saved activity or `-a --20` for the last 20 local calendar
days, including today. Events appear newest first with local timestamps.
Todo openings and closures, diary entries and achievements show short
previews. Feedback and protocols show only the recipient or project.
The view uses current records, so deleting a todo removes its events.

## Viewing logs

Add `--N` to any log view to see the last N local calendar days, including
today. For example, use `-vp @work --30`, `-vd #food --7`, `-va --1` or
`-vf Ada Lovelace --30`. Omit the number for all dates.

All views show newest entries first, using local dates. Feedback and
achievements wrap long lines under the text column.

| Command | View |
| --- | --- |
| `-vf Ada Lovelace` | Feedback for one required recipient. Press Tab to complete the name. |
| `-va` | All achievements. |
| `-vp @home` | Protocols for one project. Use `@none` for unassigned protocols. |
| `-vd` | Diary entries. Optionally add filters such as `-vd @home #food`. All filters must match. |

Protocols and diary entries appear one at a time. Press Enter for the
previous entry or Escape to leave. The oldest entry returns you to the
todo prompt automatically.

## Markdown exports

Use `-export MODE [filters]`. The app chooses a Markdown filename in your
home directory. Press Tab to complete the mode or a feedback recipient.

| Command | File |
| --- | --- |
| `-export diary` | `~/autoexport_diary_all.md` |
| `-export diary @home #food --7` | `~/autoexport_diary_@home_#food.md` |
| `-export protocol @work` | `~/autoexport_protocol_work.md` |
| `-export achievement` | `~/autoexport_achievement_all.md` |
| `-export feedback "Ada Lovelace" --30` | `~/autoexport_feedback_Ada_Lovelace.md` |

Diary and protocol entries use level-three headings with local timestamps.
Protocols require a project (`@none` for unassigned). Diary filters must all
match. Achievements and feedback appear as bullet points grouped under
German month and year headings. Feedback requires a recipient.

All modes export newest first. An optional `--7` includes the last seven
local calendar days, including today. Omit the number for all dates.
The day limit does not affect the filename. Confirm with `y` to replace an existing file or press Enter to keep it.

## Development

- `cli.dispatch` runs one command. `cli.run` manages the prompt loop.
- `task` and `dates` handle parsing, matching, ordering and calendar calculations.
- `database` handles SQLCipher. `schema` owns table creation and migrations.
- `storage` and `log_store` share project and tag lookups through `metadata`.
- `log_views` and `markdown_export` use the same entry filters.

Run the checks from the project directory. Tests use disposable home directories.

```sh
uv run python -m unittest discover -s tests
uvx ty check src tests
uvx ruff check src tests
uvx ruff format --check src tests
uv build --wheel
```
