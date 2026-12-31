"""A TextArea coloured by Pygments, which knows far more languages than tree-sitter bundles."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from functools import lru_cache

from pygments.lexer import Lexer
from pygments.lexers import get_lexer_by_name, get_lexer_for_filename, guess_lexer
from pygments.util import ClassNotFound
from rich.text import Text
from textual import events
from textual.binding import Binding
from textual.document._document import Document
from textual.document._document_navigator import DocumentNavigator
from textual.document._edit import Edit
from textual.document._history import EditHistory
from textual.document._wrapped_document import WrappedDocument
from textual.message import Message
from textual.widgets import TextArea
from textual.widgets.text_area import EditResult, Selection
from textual.worker import get_current_worker

from nook.files import printable
from nook.theme import EDITOR_THEME, style_name

Highlight = tuple[int, int | None, str]

INSTANT = 8_000  # characters that can be re-coloured between keystrokes without a hitch
BIG = 100_000  # characters that take noticeable time to wrap
TOO_LONG_LINE = 5_000  # minified files: colouring them is slow and no easier to read

# File names Pygments doesn't recognise, or gets wrong.
_LEXERS = {
    ".astro": "html",
    ".conf": "ini",
    ".entitlements": "xml",
    ".env": "bash",
    ".gitconfig": "ini",
    ".gitignore": "bash",
    ".ipynb": "json",
    ".jsonc": "json",
    ".metal": "cpp",
    ".pl": "perl",
    ".plist": "xml",
    ".r": "r",
    ".svelte": "html",
    "brewfile": "ruby",
    "cargo.lock": "toml",
    "go.mod": "go",
    "justfile": "make",
    "poetry.lock": "toml",
    "uv.lock": "toml",
    "yarn.lock": "yaml",
}
_PROSE = {"Text only", "Markdown", "reStructuredText"}


def find_lexer(name: str, text: str) -> Lexer | None:
    lowered = name.lower()
    options = {"stripnl": False, "ensurenl": False}
    try:
        for key, alias in _LEXERS.items():
            if lowered == key or (key.startswith(".") and lowered.endswith(key)):
                return get_lexer_by_name(alias, **options)
        try:
            return get_lexer_for_filename(name, text[:2000], **options)
        except ClassNotFound:
            return guess_lexer(text[:2000], **options) if text.startswith("#!") else None
    except ClassNotFound:
        return None


def highlight(
    lexer: Lexer, lines: list[str], cancelled: Callable[[], bool] = lambda: False
) -> dict[int, list[Highlight]]:
    """Colour ranges per line, as UTF-8 byte offsets (what TextArea works in)."""
    result: dict[int, list[Highlight]] = defaultdict(list)
    named = lru_cache(maxsize=None)(style_name)
    row = column = 0
    for _, token, value in lexer.get_tokens_unprocessed("\n".join(lines)):
        if cancelled():
            break
        name = named(token)
        for index, part in enumerate(value.split("\n")):
            if index:
                row += 1
                column = 0
            end = column + len(part.encode("utf-8", "surrogatepass"))
            if name and end > column:
                result[row].append((column, end, name))
            column = end
    return result


class _WrappedDocument(WrappedDocument):
    @property
    def height(self) -> int:
        # The original adds up every line, dozens of times per key press: seconds in a big file.
        return len(self._offset_to_line_info)


class Editor(TextArea):
    BINDINGS = [
        Binding("escape", "leave", "Back to files", priority=True),
        Binding("super+a", "select_all", show=False),
        Binding("ctrl+shift+z,super+shift+z", "redo", show=False),
    ]
    DEFAULT_CSS = """
    Editor, Editor:focus {
        border: none;
        padding: 0;
        width: 1fr;
        height: 1fr;
        scrollbar-size: 1 1;
        scrollbar-color: #45475a;
        scrollbar-color-hover: #585b70;
        scrollbar-color-active: #6c7086;
        scrollbar-background: #1e1e2e;
        scrollbar-background-hover: #1e1e2e;
        scrollbar-background-active: #1e1e2e;
        scrollbar-corner-color: #1e1e2e;
    }
    """

    class Leave(Message):
        """Escape was pressed."""

    def __init__(self, id: str | None = None) -> None:
        self.lexer: Lexer | None = None
        self._timer = None
        self._wrap_timer = None
        self._version = 0
        super().__init__(id=id, show_line_numbers=True, tab_behavior="indent", soft_wrap=False)
        self.register_theme(EDITOR_THEME)
        self.theme = EDITOR_THEME.name

    @property
    def language_name(self) -> str:
        return "Plain text" if self.lexer is None else self.lexer.name

    def open(self, name: str, text: str, read_only: bool) -> None:
        self.lexer = find_lexer(name, text)
        self.soft_wrap = self.lexer is None or self.lexer.name in _PROSE
        lines = text.splitlines()
        self.indent_type = "tabs" if any(line.startswith("\t") for line in lines) else "spaces"
        indents = [n for line in lines[:500] if (n := len(line) - len(line.lstrip(" "))) > 1]
        self.indent_width = 2 if indents and min(indents) == 2 else 4
        self.read_only = read_only
        self.history = EditHistory(
            max_checkpoints=50, checkpoint_timer=2.0, checkpoint_max_characters=100
        )
        self.load_text(text)

    def _set_document(self, text: str, language: str | None) -> None:
        self.document = Document(text)
        self.wrapped_document = _WrappedDocument(self.document, tab_width=self.indent_width)
        self.navigator = DocumentNavigator(self.wrapped_document)
        self._build_highlight_map()
        self.move_cursor((0, 0))
        self._rewrap_and_refresh_virtual_size()

    def _on_resize(self, event: events.Resize) -> None:
        """TextArea wraps the whole file again here, too slow to do while a border is dragged."""
        event.prevent_default()
        if self._wrap_timer is not None:
            self._wrap_timer.stop()
            self._wrap_timer = None
        if self.wrap_width == self.wrapped_document._width:
            self._line_cache.clear()
            self._refresh_size()
        elif self.document.end[0] < 2000 and sum(map(len, self.document.lines)) < BIG:
            self._rewrap_and_refresh_virtual_size()
        else:
            self._wrap_timer = self.set_timer(0.15, self._rewrap_and_refresh_virtual_size)

    # --- colouring ---

    def _build_highlight_map(self) -> None:
        """TextArea calls this after loading and after every edit."""
        self._line_cache.clear()
        self._version += 1
        self.workers.cancel_group(self, "highlight")
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        lines = self.document.lines
        if self.lexer is None or any(len(line) > TOO_LONG_LINE for line in lines):
            self._highlights = defaultdict(list)
        elif sum(map(len, lines)) <= INSTANT:
            self._highlights = highlight(self.lexer, list(lines))
        else:
            # Keep the current colours until fresh ones arrive from a thread.
            self._timer = self.set_timer(0.1, self._highlight_in_background)

    def _highlight_in_background(self) -> None:
        lexer, lines, version = self.lexer, list(self.document.lines), self._version
        if lexer is None:
            return

        def work() -> None:
            worker = get_current_worker()
            result = highlight(lexer, lines, lambda: worker.is_cancelled)
            if not worker.is_cancelled:
                self.app.call_from_thread(self._apply_highlights, result, version)

        self.run_worker(work, thread=True, exclusive=True, group="highlight")

    def _apply_highlights(self, result: dict[int, list[Highlight]], version: int) -> None:
        if version == self._version:
            self._highlights = result
            self._line_cache.clear()
            self.refresh()

    def load_text(self, text: str) -> None:
        self._highlights = defaultdict(list)  # never show the last file's colours
        super().load_text(text)

    def edit(self, edit: Edit) -> EditResult:
        self._shift_highlights(edit)
        return super().edit(edit)

    def _shift_highlights(self, edit: Edit) -> None:
        """Move existing colours along with the text, so big files don't flicker as you type."""
        (top, left), (bottom, right) = edit.top, edit.bottom
        added = edit.text.count("\n") - (bottom - top)
        if added:
            self._highlights = defaultdict(
                list,
                {
                    (row + added if row > bottom else row): ranges
                    for row, ranges in self._highlights.items()
                    if row <= top or row > bottom
                },
            )
        elif top == bottom and top in self._highlights:
            line = self.document.get_line(top)
            start, end = len(line[:left].encode()), len(line[:right].encode())
            delta = len(edit.text.encode()) - (end - start)
            self._highlights[top] = [
                (a + delta if a >= end else a, b + delta if b and b >= end else b, name)
                for a, b, name in self._highlights[top]
            ]

    def get_line(self, line_index: int) -> Text:
        return Text(printable(self.document.get_line(line_index)), end="", no_wrap=True)

    def pointer_at(self, x: int, y: int) -> str:
        return "text" if x >= self.gutter_width else "default"

    # --- keys ---

    def action_leave(self) -> None:
        self.post_message(self.Leave())

    async def _on_key(self, event: events.Key) -> None:
        if event.key == "enter" and not self.read_only:
            # Carry the indentation over to the new line.
            event.stop()
            event.prevent_default()
            start, end = self.selection
            row, column = min(start, end)
            before = self.document.get_line(row)[:column]
            indent = before[: len(before) - len(before.lstrip(" \t"))]
            self._replace_via_keyboard("\n" + indent, start, end)
            return
        await super()._on_key(event)

    def place_cursor(self, selection: Selection) -> None:
        """Restore a cursor saved earlier, allowing for the text having changed since."""
        self.selection = Selection(
            self.clamp_visitable(selection.start), self.clamp_visitable(selection.end)
        )
