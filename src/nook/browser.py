"""The left panel: the current folder as an expandable tree, with sorting, a filter and renaming."""

from __future__ import annotations

import time
from dataclasses import dataclass, replace
from pathlib import Path

from rich.segment import Segment
from rich.style import Style
from textual import events, on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.strip import Strip
from textual.widget import Widget
from textual.widgets import Input, OptionList, Static
from textual.widgets.input import Selection
from textual.widgets.option_list import Option
from textual.worker import get_current_worker

from nook import files, icons, settings, sorting, theme
from nook.dialog import Dialog
from nook.files import Entry, printable
from nook.panel import Panel

_BG = Style(bgcolor=theme.BG)
_STRIPE = Style(bgcolor=theme.STRIPE)
SIZE_WIDTH = 10
MIN_WIDTH_WITH_SIZES = 32
HELD_KEY_GAP = 0.6  # longer than the longest usual wait before a held key repeats


@dataclass(frozen=True)
class Row:
    """One line of the list, holding everything it displays."""

    entry: Entry
    depth: int
    expanded: bool
    size: str

    @property
    def arrow_column(self) -> int:
        return 2 + 2 * self.depth

    @property
    def name_column(self) -> int:
        return self.arrow_column + 4


class FileList(Widget, can_focus=True):
    ALLOW_SELECT = False  # dragging would select text instead of clicking a row
    BINDINGS = [
        Binding("up,k", "move(-1)", show=False),
        Binding("down,j", "move(1)", show=False),
        Binding("pageup", "page(-1)", show=False),
        Binding("pagedown", "page(1)", show=False),
        Binding("home,g", "move(-1000000)", show=False),
        Binding("end,G", "move(1000000)", show=False),
        Binding("enter", "open", show=False),
        Binding("o", "open_in_app", show=False),
        Binding("r,f2,ctrl+r", "rename", show=False),
        Binding("backspace", "trash", show=False),
    ]
    DEFAULT_CSS = f"""
    FileList {{ width: 1fr; height: 1fr; background: {theme.BG}; }}
    FileList Input {{
        position: absolute;
        width: 1fr;
        background: #313244;
        background-tint: transparent;
        color: {theme.TEXT};
    }}
    """

    class Highlighted(Message):
        def __init__(self, entry: Entry | None) -> None:
            super().__init__()
            self.entry = entry

    class Opened(Message):
        """Enter: go into a folder, edit a text file."""

        def __init__(self, entry: Entry) -> None:
            super().__init__()
            self.entry = entry

    class OpenedInApp(Message):
        """Open with the default application, as Finder would."""

        def __init__(self, entry: Entry) -> None:
            super().__init__()
            self.entry = entry

    class Toggled(Message):
        """A folder's arrow was clicked."""

        def __init__(self, entry: Entry) -> None:
            super().__init__()
            self.entry = entry

    class TrashRequested(Message):
        def __init__(self, entry: Entry) -> None:
            super().__init__()
            self.entry = entry

    class RenameRequested(Message):
        def __init__(self, entry: Entry, new_name: str) -> None:
            super().__init__()
            self.entry = entry
            self.new_name = new_name

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[Row] = []
        self.unsaved: set[Path] = set()
        self.cursor = 0
        self.top = 0
        self.empty_text = ""
        self.renaming: Entry | None = None
        self._last_clicked: Path | None = None
        self._last_trash_key = -1.0

    @property
    def entries(self) -> list[Entry]:
        return [row.entry for row in self.rows]

    @property
    def current_row(self) -> Row | None:
        return self.rows[self.cursor] if self.rows else None

    @property
    def current(self) -> Entry | None:
        return self.rows[self.cursor].entry if self.rows else None

    def show(self, rows: list[Row], cursor: int, empty_text: str) -> None:
        self.rows = rows
        self.empty_text = empty_text
        self.cursor = max(0, min(cursor, len(rows) - 1))
        self._cursor_moved()

    def show_size(self, path: Path, size: str) -> None:
        for index, row in enumerate(self.rows):
            if row.entry.path == path:
                self.rows[index] = replace(row, size=size)
                self.refresh()
                return

    def _cursor_moved(self) -> None:
        self._keep_cursor_visible()
        self.refresh()
        # Without an explicit sender, Textual stops the message at whichever widget called us.
        self.post_message(self.Highlighted(self.current).set_sender(self))

    def _keep_cursor_visible(self) -> None:
        height = max(self.size.height, 1)
        self.top = max(0, min(self.top, len(self.rows) - height))
        self.top = max(self.cursor - height + 1, min(self.top, self.cursor))

    def on_resize(self) -> None:
        self._keep_cursor_visible()
        self.refresh()

    def render_line(self, y: int) -> Strip:
        width = self.size.width
        index = self.top + y
        if index >= len(self.rows):
            text = f"  {self.empty_text}" if y == 0 and not self.rows else ""
            line = Strip([Segment(text, _BG + Style(color=theme.DIM))])
            return line.adjust_cell_length(width, _BG)
        row = self.rows[index]
        entry = row.entry
        background = _STRIPE if index % 2 else _BG
        selected = index == self.cursor
        arrow = " " if not entry.is_dir else icons.EXPANDED if row.expanded else icons.COLLAPSED
        glyph, colour = icons.icon_for(entry.name, entry.is_dir, entry.is_link)
        name_style = background + Style(color=theme.SELECTED if selected else theme.FG)
        segments = [
            Segment(
                f"{icons.CURSOR if selected else ' '} ", background + Style(color=theme.CURSOR)
            ),
            Segment("  " * row.depth + f"{arrow} ", background + Style(color=theme.DIM)),
            Segment(f"{glyph} ", background + Style(color=colour or theme.TEXT)),
            Segment(printable(entry.name), name_style),
        ]
        size = row.size.rjust(SIZE_WIDTH) if width >= MIN_WIDTH_WITH_SIZES else ""
        dot = " ●" if entry.path in self.unsaved else ""
        room = width - len(size) - len(dot)
        line = Strip(segments)
        if line.cell_length > room:
            line = Strip([*line.crop(0, max(room - 3, 0)), Segment("...", name_style)])
        if dot:
            line = Strip([*line, Segment(dot, background + Style(color=theme.UNSAVED))])
        line = line.adjust_cell_length(width - len(size), background)
        return Strip([*line, Segment(size, background + Style(color=theme.DIM))])

    def pointer_at(self, x: int, y: int) -> str:
        return "pointer" if self.top + y < len(self.rows) else "default"

    # --- moving ---

    def action_move(self, by: int) -> None:
        if self.renaming or not self.rows:
            return
        target = max(0, min(self.cursor + by, len(self.rows) - 1))
        if target != self.cursor:
            self.cursor = target
            self._cursor_moved()

    def action_page(self, direction: int) -> None:
        self.action_move(direction * max(self.size.height - 1, 1))

    def action_open(self) -> None:
        if self.current and not self.renaming:
            self.post_message(self.Opened(self.current))

    def action_open_in_app(self) -> None:
        if self.current and not self.renaming:
            self.post_message(self.OpenedInApp(self.current))

    def action_trash(self) -> None:
        # Terminals report a held key as many presses. Only the first may count, or resting a
        # finger on it would empty the folder.
        now = time.monotonic()
        held = now - self._last_trash_key < HELD_KEY_GAP
        self._last_trash_key = now
        if self.current and not self.renaming and not held:
            self.post_message(self.TrashRequested(self.current))

    def on_click(self, event: events.Click) -> None:
        index = self.top + event.y
        if self.renaming or event.widget is not self or index >= len(self.rows):
            return
        self.action_move(index - self.cursor)
        row = self.rows[index]
        entry = row.entry
        if entry.is_dir and abs(event.x - row.arrow_column) <= 1:
            self._last_clicked = None
            self.post_message(self.Toggled(entry))
        elif event.chain == 2 and self._last_clicked == entry.path:
            # The check guards against the list having moved between the two clicks.
            self._last_clicked = None
            self.post_message(self.Opened(entry) if entry.is_dir else self.OpenedInApp(entry))
        else:
            self._last_clicked = entry.path

    def on_mouse_scroll_down(self) -> None:
        self.action_move(1)

    def on_mouse_scroll_up(self) -> None:
        self.action_move(-1)

    # --- renaming ---

    def action_rename(self) -> None:
        row = self.current_row
        if row is None or self.renaming:
            return
        entry = row.entry
        self.renaming = entry
        field = Input(entry.name, compact=True, select_on_focus=False)
        field.styles.offset = (row.name_column, self.cursor - self.top)
        field.styles.width = max(self.size.width - row.name_column, 1)
        self.mount(field)
        field.focus()
        # Folders: select the whole name. Files: leave the extension out of the selection.
        stem = len(entry.name) if entry.is_dir else len(Path(entry.name).stem)
        self.call_after_refresh(setattr, field, "selection", Selection(0, stem))

    def finish_rename(self) -> None:
        if self.renaming:
            self.renaming = None
            had_focus = self.has_focus_within
            self.query(Input).remove()
            if had_focus:
                self.focus()

    @on(Input.Submitted)
    def _rename_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        if self.renaming:
            self.post_message(self.RenameRequested(self.renaming, event.value))

    @on(Input.Changed)
    def _rename_changed(self, event: Input.Changed) -> None:
        event.stop()

    def on_descendant_blur(self) -> None:
        # Clicking elsewhere abandons the rename; switching to another window doesn't.
        if self.app.app_focus:
            self.finish_rename()


class SortMenu(Dialog):
    """Pick a sort order. Picking the current one again turns it around."""

    BINDINGS = [
        Binding("escape,q,s", "dismiss('')", show=False),
        Binding("j", "app.simulate_key('down')", show=False),
        Binding("k", "app.simulate_key('up')", show=False),
    ]
    DEFAULT_CSS = f"""
    SortMenu {{ align: center middle; background: {theme.BG} 60%; }}
    SortMenu OptionList, SortMenu OptionList:focus {{
        width: 32;
        pointer: pointer;
        height: auto;
        padding: 0 1;
        background: {theme.BG};
        background-tint: transparent;
        color: {theme.FG};
        border: round {theme.BORDER_ACTIVE};
        border-title-color: {theme.HEADER_PATH};
        & > .option-list--option-highlighted {{
            background: #313244;
            color: {theme.SELECTED};
            text-style: none;
        }}
        & > .option-list--option-hover {{ background: #313244; }}
    }}
    """

    def __init__(self, current: str, backwards: bool) -> None:
        super().__init__()
        self.current = current
        self.mark = _direction_icon(current, backwards)

    def compose(self) -> ComposeResult:
        options = OptionList(
            *(
                Option(f"{self.mark if key == self.current else ' '} {label}", id=key)
                for key, label in sorting.SORTS.items()
            )
        )
        options.border_title = "Sort by"
        options.highlighted = list(sorting.SORTS).index(self.current)
        yield options

    @on(OptionList.OptionSelected)
    def _chosen(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option.id)

    def on_click(self, event: events.Click) -> None:
        if event.widget is self:
            self.dismiss("")


def _direction_icon(sort: str, backwards: bool) -> str:
    goes_up = (sort == "name") != backwards  # names start at A, everything else at the top end
    return icons.SORT_UP if goes_up else icons.SORT_DOWN


@dataclass
class _Measured:
    text: str
    size: int | None
    folder_changed: int
    at: float


class BrowserPanel(Panel):
    BINDINGS = [
        Binding("right,l", "expand", show=False),
        Binding("left,h", "collapse", show=False),
        Binding("slash", "search", show=False),
        Binding("s", "sort", show=False),
        Binding("full_stop", "toggle_hidden", show=False),
        Binding("escape", "cancel", show=False),
        Binding("up", "app.move_list(-1)", show=False),
        Binding("down", "app.move_list(1)", show=False),
    ]
    DEFAULT_CSS = f"""
    #search-row {{ height: 1; }}
    #search-icon {{ width: 3; color: {theme.HEADER_ICON}; background: {theme.BG}; }}
    #search {{
        width: 1fr;
        background: {theme.BG};
        background-tint: transparent;
        color: {theme.TEXT};
        &>.input--placeholder {{ color: {theme.FG}; }}
    }}
    """

    def __init__(self, folder: Path, select: Path | None = None) -> None:
        super().__init__()
        self.folder = folder
        self.show_hidden = True
        self.sort, self.backwards = settings.load_sort()
        self.expanded: set[Path] = set()
        self.icon = (icons.DIRECTORY, theme.HEADER_ICON)
        self._first_selection = select
        self._remembered: dict[Path, Path] = {}
        self._seen: dict[Path, int] = {}
        """Modification times of the folders on display, to notice when their contents change."""
        self._sizes: dict[Path, _Measured] = {}
        self._measuring: list[Path] = []
        self._opened: dict[Path, float | None] = {}
        self._asking: list[Path] = []
        self._dragging = False

    def compose(self) -> ComposeResult:
        with Vertical(classes="body"):
            with Horizontal(id="search-row"):
                yield Static(f" {icons.SEARCH} ", id="search-icon")
                yield Input(placeholder="(/) Type something", id="search", compact=True)
            yield FileList()

    @property
    def list(self) -> FileList:
        return self.query_one(FileList)

    @property
    def search(self) -> Input:
        return self.query_one("#search", Input)

    def on_mount(self) -> None:
        self.go_to(self.folder, self._first_selection)
        self.set_interval(1, self._reload_if_changed)

    # --- reading folders ---

    def go_to(self, folder: Path, select: Path | None = None) -> None:
        if self.list.current:
            self._remembered[self.folder] = self.list.current.path
        self.folder = folder
        with self.prevent(Input.Changed):
            self.search.value = ""
        # Coming back to a folder is a good moment to bring slow-to-find facts up to date.
        self._opened.clear()
        for measured in self._sizes.values():
            if time.monotonic() - measured.at > 60:
                measured.folder_changed = -1
        self.list.cursor = 0
        self.reload(select or self._remembered.get(folder))

    def reload(self, select: Path | None = None, keep_visible: bool = False) -> None:
        """Read the folder again, keeping the cursor on the same item where possible.

        keep_visible drops the filter if it would hide the item to select.
        """
        if keep_visible and select and self.search.value.lower() not in select.name.lower():
            with self.prevent(Input.Changed):
                self.search.value = ""
        if select is None and self.list.current:
            select = self.list.current.path
        rows, problem = self._read_rows()
        paths = [row.entry.path for row in rows]
        cursor = paths.index(select) if select in paths else self.list.cursor
        self.title = printable(str(self.folder))
        self.list.show(
            rows, cursor, problem or ("No matches" if self.search.value else "Empty folder")
        )
        self._find_sizes()
        self._find_opened_times()

    def _read_rows(self) -> tuple[list[Row], str]:
        self._seen = {}
        try:
            return self._rows_in(self.folder, 0, self.search.value.lower()), ""
        except OSError as error:
            return [], error.strerror or "Can't be read"

    def _rows_in(self, folder: Path, depth: int, wanted: str) -> list[Row]:
        self._seen[folder] = folder.stat().st_mtime_ns
        entries = files.list_dir(folder, self.show_hidden)
        rows = []
        for entry in sorting.sort_entries(entries, self.sort, self.backwards, self._sort_value):
            expanded = entry.is_dir and entry.path in self.expanded
            inside: list[Row] = []
            if expanded:
                try:
                    inside = self._rows_in(entry.path, depth + 1, wanted)
                except OSError:
                    expanded = False
            if inside or wanted in entry.name.lower():
                rows.append(Row(entry, depth, expanded, self._size_text(entry)))
                rows += inside
        return rows

    def _sort_value(self, entry: Entry) -> float | None:
        if self.sort == "size":
            if not entry.is_dir:
                return entry.size
            measured = self._sizes.get(entry.path)
            return measured.size if measured else None
        if self.sort == "added":
            return sorting.added_time(entry.path)
        if self.sort == "opened":
            return self._opened.get(entry.path)
        return entry.changed

    def _reload_if_changed(self) -> None:
        if self.list.renaming:
            return
        folder = self.folder
        while not folder.is_dir() and folder != folder.parent:
            folder = folder.parent
        if folder != self.folder:
            self.go_to(folder)
            return
        if len(self.list.rows) > 2000 and not self._folders_changed():
            return  # too many to re-read every second just in case a size is different
        if self._read_rows()[0] != self.list.rows:
            self._reload_in_place()

    def _folders_changed(self) -> bool:
        try:
            return any(path.stat().st_mtime_ns != seen for path, seen in self._seen.items())
        except OSError:
            return True

    def _reload_in_place(self) -> None:
        """Reload without being asked: someone at the top of the list stays at the top."""
        top = self.list.cursor == 0 and self.sort != "name" and self.list.rows
        if not top:
            self.reload()
            return
        rows, _ = self._read_rows()
        self.reload(rows[0].entry.path if rows else None)

    def contents_changed(self) -> None:
        """A file was saved, so the sizes of the folders around it are out of date."""
        for measured in self._sizes.values():
            measured.folder_changed, measured.at = -1, 0
        self._reload_in_place()

    def was_opened(self, path: Path) -> None:
        self._opened[path] = time.time()
        if self.sort == "opened":
            self._reload_in_place()

    def path_renamed(self, old: Path, new: Path) -> None:
        self.expanded = {files.moved(path, old, new) for path in self.expanded}
        self._sizes = {files.moved(path, old, new): size for path, size in self._sizes.items()}
        self._opened = {files.moved(path, old, new): at for path, at in self._opened.items()}
        self._remembered = {
            files.moved(folder, old, new): files.moved(path, old, new)
            for folder, path in self._remembered.items()
        }

    # --- facts that take a while, found in the background ---

    def _size_text(self, entry: Entry) -> str:
        if not entry.is_dir:
            return files.human_size(entry.size)
        if not self._should_measure(entry):
            return "--"
        measured = self._sizes.get(entry.path)
        return measured.text if measured else "..."

    def _should_measure(self, entry: Entry) -> bool:
        """Leave out links, and folders that are vast or make macOS ask for permission."""
        home = Path.home()
        private = {"Desktop", "Documents", "Downloads", "Library", "Movies", "Music", "Pictures"}
        return not (
            entry.is_link
            or home.is_relative_to(entry.path)
            or (entry.path.parent == home and entry.name in private)
            or entry.path.parent == Path("/Volumes")
        )

    def _find_sizes(self) -> None:
        now = time.monotonic()
        wanted = []
        for entry in self.list.entries:
            if entry.is_dir and self._should_measure(entry):
                known = self._sizes.get(entry.path)
                # The pause stops a busy folder from being measured over and over.
                if known is None or (known.folder_changed != entry.changed and now - known.at > 10):
                    wanted.append(entry)
        paths = [entry.path for entry in wanted]
        if paths == self._measuring:
            return
        self._measuring = paths

        def work() -> None:
            worker = get_current_worker()
            for entry in wanted:
                measured = files.measure_folder(entry.path, lambda: worker.is_cancelled)
                if worker.is_cancelled:
                    return
                self.app.call_from_thread(found, entry, measured)
            self.app.call_from_thread(finished)

        def found(entry: Entry, measured: files.FolderSize | None) -> None:
            size = measured.size if measured else None
            text = "--" if size is None else files.human_size(size)
            self._sizes[entry.path] = _Measured(text, size, entry.changed, time.monotonic())
            self.list.show_size(entry.path, text)

        def finished() -> None:
            if self._measuring == paths:
                self._measuring = []
                if self.sort == "size" and not self.list.renaming:
                    self._reload_in_place()

        self.run_worker(work, thread=True, exclusive=True, group="sizes")

    def _find_opened_times(self) -> None:
        if self.sort != "opened":
            return
        wanted = [path for e in self.list.entries if (path := e.path) not in self._opened]
        if not wanted or wanted == self._asking:
            return
        self._asking = wanted

        def work() -> None:
            self.app.call_from_thread(found, sorting.opened_times(wanted))

        def found(times: dict[Path, float | None]) -> None:
            self._opened = times | self._opened
            if self._asking == wanted:
                self._asking = []
            if self.sort == "opened" and not self.list.renaming:
                self._reload_in_place()

        self.run_worker(work, thread=True, exclusive=True, group="opened")

    # --- actions ---

    @on(FileList.Highlighted)
    def _update_labels(self) -> None:
        position = self.list.cursor + 1 if self.list.rows else 0
        self.labels = (
            f"{_direction_icon(self.sort, self.backwards)} {sorting.SORTS[self.sort]}",
            f"{position}/{len(self.list.rows)}",
        )

    def action_expand(self) -> None:
        """Open the folder's dropdown, or step into it if it's open already."""
        row = self.list.current_row
        if row is None or not row.entry.is_dir or not self.list.has_focus:
            return
        if not row.expanded:
            self._toggle(row.entry)
            return
        below = self.list.rows[self.list.cursor + 1 : self.list.cursor + 2]
        if below and below[0].depth > row.depth:
            self.list.action_move(1)

    def action_collapse(self) -> None:
        """Close the dropdown, or go to the folder this item is in."""
        row = self.list.current_row
        if not self.list.has_focus:
            return
        if row and row.expanded:
            self._toggle(row.entry)
        elif row and row.depth:
            paths = [entry.path for entry in self.list.entries]
            self.list.action_move(paths.index(row.entry.path.parent) - self.list.cursor)
        else:
            self.action_parent()

    @on(FileList.Toggled)
    def _arrow_clicked(self, event: FileList.Toggled) -> None:
        self._toggle(event.entry)

    def _toggle(self, entry: Entry) -> None:
        self.expanded ^= {entry.path}
        self.reload(entry.path)

    def action_parent(self) -> None:
        if self.list.has_focus and self.folder != self.folder.parent:
            self.go_to(self.folder.parent, self.folder)

    def action_toggle_hidden(self) -> None:
        self.show_hidden = not self.show_hidden
        self.reload()

    def action_sort(self) -> None:
        self.app.push_screen(SortMenu(self.sort, self.backwards), self._sort_chosen)

    def _sort_chosen(self, sort: str | None) -> None:
        if not sort:
            return
        self.backwards = sort == self.sort and not self.backwards
        self.sort = sort
        settings.save_sort(self.sort, self.backwards)
        self._opened.clear()
        rows, _ = self._read_rows()
        self.reload(rows[0].entry.path if rows else None)
        self._update_labels()

    def on_mouse_down(self, event: events.MouseDown) -> None:
        self._dragging = event.widget is self and self.on_divider(event.x)

    def on_click(self, event: events.Click) -> None:
        """The frame: the path at the top goes up a folder, the bottom edge changes the sorting."""
        if event.widget is not self or self._dragging:
            return
        if event.y == 1:
            self.list.focus()
            self.action_parent()
        elif event.y == self.size.height - 1:
            self.action_sort()

    def pointer_at(self, x: int, y: int) -> str:
        if self.on_divider(x):
            return super().pointer_at(x, y)
        goes_up = y == 1 and self.folder != self.folder.parent
        return "pointer" if goes_up or y == self.size.height - 1 else "default"

    def action_search(self) -> None:
        self.search.focus()

    def action_cancel(self) -> None:
        if self.list.renaming:
            self.list.finish_rename()
            return
        self.search.value = ""
        self.list.focus()

    @on(Input.Changed, "#search")
    def _filter(self) -> None:
        selected = self.list.current
        self.list.cursor = 0
        self.reload(selected.path if selected else None)

    @on(Input.Submitted, "#search")
    def _filter_done(self) -> None:
        self.list.focus()
