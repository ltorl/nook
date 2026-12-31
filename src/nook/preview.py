"""The right panel: an editor for text, a table of facts for everything else."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from rich.table import Table
from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.containers import Vertical, VerticalScroll
from textual.document._history import EditHistory
from textual.geometry import Offset
from textual.message import Message
from textual.widgets import Static
from textual.widgets.text_area import Selection
from textual.worker import get_current_worker

from nook import files, icons, theme
from nook.editor import Editor
from nook.files import Entry, Row, TextFile, printable
from nook.panel import Panel


@dataclass
class Draft:
    """Unsaved edits to a file that isn't on screen right now."""

    file: TextFile
    text: str
    selection: Selection
    scroll: Offset
    history: EditHistory


class PreviewPanel(Panel):
    DEFAULT_CSS = f"""
    PreviewPanel {{ width: 1fr; }}
    #facts {{ width: 1fr; height: 1fr; padding: 0 1; scrollbar-size: 1 1; }}
    #facts-table {{ width: 1fr; height: auto; background: {theme.BG}; color: {theme.TEXT}; }}
    """

    class UnsavedChanged(Message):
        """The set of files with unsaved edits is different now."""

    def __init__(self) -> None:
        super().__init__()
        self.entry: Entry | None = None
        self.file: TextFile | None = None
        self.drafts: dict[Path, Draft] = {}
        self._rows: list[Row] = []
        self._facts_signature: tuple[int, int] | None = None

    def compose(self) -> ComposeResult:
        with Vertical(classes="body"):
            yield Editor(id="editor")
            with VerticalScroll(id="facts", can_focus=False):
                yield Static(id="facts-table")

    def on_mount(self) -> None:
        self.editor.display = False
        self.set_interval(1, self._reload_if_changed)

    @property
    def editor(self) -> Editor:
        return self.query_one(Editor)

    @property
    def unsaved_paths(self) -> set[Path]:
        paths = set(self.drafts)
        if self.file and self._is_dirty():
            paths.add(self.file.path)
        return paths

    def _is_dirty(self) -> bool:
        return (
            self.file is not None and not self.file.read_only and self.editor.text != self.file.text
        )

    # --- showing things ---

    def show(self, entry: Entry | None) -> None:
        if entry == self.entry:
            return
        self._put_away()
        self.entry = entry
        self._open_entry()

    def _put_away(self) -> None:
        """Leave the current file, keeping its edits for later."""
        if self.file and self._is_dirty():
            editor = self.editor
            self.drafts[self.file.path] = Draft(
                self.file, editor.text, editor.selection, editor.scroll_offset, editor.history
            )
        self.file = None

    def _open_entry(self) -> None:
        self.workers.cancel_group(self, "facts")
        entry = self.entry
        if entry is None:
            self.title, self.icon = "", ("", theme.HEADER_ICON)
            self._show_facts([])
            return
        self.title = printable(str(entry.path))
        glyph, colour = icons.icon_for(entry.name, entry.is_dir, entry.is_link)
        self.icon = (glyph, colour or theme.TEXT)

        if draft := self.drafts.pop(entry.path, None):
            self._show_editor(draft.file, draft)
            return
        try:
            file = None if entry.is_dir or files.is_archive(entry) else files.read_text(entry.path)
            if file:
                self._show_editor(file)
                return
            rows = files.metadata(entry)
        except OSError as error:
            rows = [("Name", entry.name), ("Problem", error.strerror or str(error))]
        self._show_facts(rows)

    def _show_editor(self, file: TextFile, draft: Draft | None = None) -> None:
        editor = self.editor
        editor.open(file.path.name, draft.text if draft else file.text, bool(file.read_only))
        if draft:
            editor.history = draft.history
            editor.place_cursor(draft.selection)
            editor.scroll_to(*draft.scroll, animate=False)
        else:
            editor.scroll_to(0, 0, animate=False)
        self.file = file
        self.query_one("#facts").display = False
        editor.display = True
        self._update_labels()

    def _show_facts(self, rows: list[Row]) -> None:
        self._rows = rows
        self._draw_facts()
        self.editor.display = False
        self.query_one("#facts").display = True
        self.unsaved = False
        self.labels = ()
        entry = self.entry
        self._facts_signature = files.signature(entry.path) if entry else None
        if entry and (entry.is_dir or files.is_archive(entry)):
            # A short wait so that scrolling past folders doesn't start walking each one.
            self.set_timer(0.15, lambda: self._find_slow_facts(entry))

    def _draw_facts(self) -> None:
        table = Table.grid(padding=(0, 2))
        table.add_column(style=theme.HEADER_PATH, no_wrap=True)
        table.add_column(style=theme.TEXT, overflow="fold")
        for label, value in self._rows:
            table.add_row(label, Text(printable(value)))
        self.query_one("#facts-table", Static).update(table)

    def _find_slow_facts(self, entry: Entry) -> None:
        if entry != self.entry or self.file:
            return

        def work() -> None:
            worker = get_current_worker()
            try:
                rows = files.slow_metadata(entry, lambda: worker.is_cancelled)
            except OSError:
                return
            if not worker.is_cancelled:
                self.app.call_from_thread(self._add_slow_facts, entry, rows)

        self.run_worker(work, thread=True, exclusive=True, group="facts")

    def _add_slow_facts(self, entry: Entry, rows: list[Row]) -> None:
        if rows and entry == self.entry and not self.file:
            after = [label for label, _ in self._rows].index("Modified")
            self._rows[after:after] = rows
            self._draw_facts()

    def _reload_if_changed(self) -> None:
        """Pick up changes other programs make, unless there are edits here to protect."""
        if self.entry is None:
            return
        now = files.signature(self.entry.path)
        if now is None:
            return
        if self.file is None:
            if now != self._facts_signature:
                self._open_entry()
        elif now != self.file.signature and not self._is_dirty():
            selection, scroll = self.editor.selection, self.editor.scroll_offset
            self.file = None
            self._open_entry()
            if self.file:
                self.editor.place_cursor(selection)
                self.editor.scroll_to(*scroll, animate=False)

    @on(Editor.Changed)
    @on(Editor.SelectionChanged)
    def _update_labels(self) -> None:
        if self.file is None:
            return
        dirty = self._is_dirty()
        if dirty != self.unsaved:
            self.unsaved = dirty
        self.post_message(self.UnsavedChanged().set_sender(self))
        row, column = self.editor.cursor_location
        note = f"read-only: {self.file.read_only}" if self.file.read_only else ""
        labels = (note, self.editor.language_name, f"{row + 1}:{column + 1}")
        self.labels = tuple(label for label in labels if label)

    # --- saving and renaming ---

    def changed_on_disk(self) -> bool:
        return self.file is not None and files.signature(self.file.path) != self.file.signature

    def save(self) -> None:
        """Write the file on screen. Raises OSError or UnicodeError if that fails."""
        if self.file:
            files.write_text(self.file, self.editor.text)
            self._update_labels()

    def save_all(self) -> None:
        if self._is_dirty():
            self.save()
        for path, draft in list(self.drafts.items()):
            files.write_text(draft.file, draft.text)
            del self.drafts[path]
        self.post_message(self.UnsavedChanged().set_sender(self))

    def conflicts(self) -> list[Path]:
        """Unsaved files that another program has changed in the meantime."""
        open_files = [draft.file for draft in self.drafts.values()]
        if self.file and self._is_dirty():
            open_files.append(self.file)
        return [f.path for f in open_files if files.signature(f.path) != f.signature]

    def unsaved_inside(self, path: Path) -> list[Path]:
        return sorted(p for p in self.unsaved_paths if p.is_relative_to(path))

    def forget(self, path: Path) -> None:
        """Let go of a file, or everything in a folder, that has been moved to the Trash."""
        self.drafts = {p: d for p, d in self.drafts.items() if not p.is_relative_to(path)}
        if self.file and self.file.path.is_relative_to(path):
            self.file = None
        self.post_message(self.UnsavedChanged().set_sender(self))

    def path_renamed(self, old: Path, new: Path) -> None:
        """Keep unsaved edits attached to a file when it, or a folder above it, is renamed."""

        def moved(path: Path) -> Path:
            return files.moved(path, old, new)

        self.drafts = {moved(path): draft for path, draft in self.drafts.items()}
        for draft in self.drafts.values():
            draft.file.path = moved(draft.file.path)
        if self.file:
            self.file.path = moved(self.file.path)
