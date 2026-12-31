from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from rich.text import Text
from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import Static

from nook import files, iterm, pointer, theme
from nook.browser import BrowserPanel, FileList, SortMenu
from nook.dialog import Dialog
from nook.editor import Editor
from nook.files import printable
from nook.panels import Panels
from nook.pointer import PointerScreen
from nook.preview import PreviewPanel


def key_hints(*pairs: tuple[str, str]) -> Text:
    text = Text(no_wrap=True, overflow="ellipsis")
    for key, meaning in pairs:
        text.append(f" {key} ", theme.HOTKEY).append(f"{meaning}  ", theme.DIM)
    return text


class Question(Dialog):
    """Asks something and returns the key that was pressed ("" for escape)."""

    DEFAULT_CSS = f"""
    Question {{ align: center middle; background: {theme.BG} 60%; }}
    Question Static {{
        width: auto;
        max-width: 80%;
        height: auto;
        padding: 1 3;
        background: {theme.BG};
        color: {theme.TEXT};
        border: round {theme.BORDER_ACTIVE};
    }}
    """

    def __init__(self, question: str, *choices: tuple[str, str]) -> None:
        super().__init__()
        self.question = question
        self.choices = choices

    def compose(self) -> ComposeResult:
        text = Text(f"{self.question}\n\n")
        text.append_text(key_hints(*self.choices, ("esc", "cancel")))
        yield Static(text)

    def on_key(self, event) -> None:
        event.stop()
        if event.key == "escape":
            self.dismiss("")
        elif event.key in {key for key, _ in self.choices}:
            self.dismiss(event.key)


class MainScreen(PointerScreen, inherit_bindings=False):
    """Textual's screen without Tab and Shift+Tab, which would jump between the panels."""

    BINDINGS = [Binding("super+c", "screen.copy_text", show=False)]


class NookApp(App[None]):
    ENABLE_COMMAND_PALETTE = False
    TITLE = "nook"
    CSS = f"""
    MainScreen {{ background: {theme.BG}; layout: vertical; }}
    #status {{ height: 1; background: {theme.BG}; }}
    """
    BINDINGS = [
        Binding("super+s,ctrl+s", "save", "Save", priority=True),
        Binding("ctrl+c", "copy_or_close", show=False, priority=True),
        Binding("q,ctrl+q", "quit", show=False),
        Binding("ctrl+equals_sign,ctrl+plus", "zoom(1)", show=False, priority=True),
        Binding("ctrl+minus,ctrl+underscore", "zoom(-1)", show=False, priority=True),
        Binding("ctrl+0", "zoom(0)", show=False, priority=True),
    ]

    def __init__(self, folder: Path, select: Path | None = None) -> None:
        super().__init__()
        self._start = (folder, select)
        self._message_timer = None

    def compose(self) -> ComposeResult:
        yield Panels(BrowserPanel(*self._start), PreviewPanel())
        yield Static(id="status")

    def get_default_screen(self) -> Screen:
        return MainScreen(id="_default")

    def on_mount(self) -> None:
        self.browser.list.focus()

    @property
    def browser(self) -> BrowserPanel:
        return self.screen_stack[0].query_one(BrowserPanel)

    @property
    def preview(self) -> PreviewPanel:
        return self.screen_stack[0].query_one(PreviewPanel)

    def _set_pointer_shape(self, shape: str) -> None:
        super()._set_pointer_shape(pointer.shape_name(shape))

    # --- status line ---

    def say(self, message: str, colour: str = theme.SUCCESS) -> None:
        """Show a message in place of the key hints for a moment."""
        self._set_status(Text(f" {printable(message)}", colour, no_wrap=True))
        if self._message_timer:
            self._message_timer.stop()
        self._message_timer = self.set_timer(4, self._show_hints)

    def _set_status(self, text: Text) -> None:
        self.screen_stack[0].query_one("#status", Static).update(text)

    @on(Editor.Leave)
    def _leave_editor(self) -> None:
        self.browser.list.focus()

    def on_descendant_focus(self) -> None:
        self._show_hints()

    def _show_hints(self) -> None:
        if self._message_timer:
            self._message_timer.stop()
            self._message_timer = None
        browser = self.browser
        if browser.list.renaming:
            hints = [("enter", "rename"), ("esc", "cancel")]
        elif browser.search.has_focus:
            hints = [("enter", "keep filter"), ("esc", "clear")]
        elif self.preview.editor.has_focus:
            hints = [
                ("cmd+s" if iterm.cmd_s_works() else "ctrl+s", "save"),
                ("esc", "back to files"),
                ("ctrl+c", "close"),
            ]
        else:
            hints = [
                ("enter", "open"),
                ("r", "rename"),
                ("backspace", "trash"),
                ("/", "search"),
                ("s", "sort"),
                (".", "hidden files"),
                ("ctrl+c", "close"),
            ]
        self._set_status(key_hints(*hints))

    # --- list and preview working together ---

    @on(FileList.Highlighted)
    def _highlighted(self, event: FileList.Highlighted) -> None:
        # Messages queue up when scrolling fast; only the latest one matters.
        if event.entry == self.browser.list.current:
            self.preview.show(event.entry)

    @on(FileList.Opened)
    def _opened(self, event: FileList.Opened) -> None:
        if event.entry.is_dir:
            self.browser.go_to(event.entry.path)
        elif not self._edit():
            self._open_in_default_app(event.entry.path)

    @on(FileList.OpenedInApp)
    def _opened_in_app(self, event: FileList.OpenedInApp) -> None:
        self._open_in_default_app(event.entry.path)

    def _open_in_default_app(self, path: Path) -> None:
        def work() -> None:
            problem = files.open_in_default_app(path)
            self.call_from_thread(opened, problem)

        def opened(problem: str) -> None:
            if problem:
                self.say(f"Can't open {path.name}: {problem}", theme.ERROR)
            else:
                self.browser.was_opened(path)
                self.say(f"Opened {path.name}")

        self.run_worker(work, thread=True)

    @on(PreviewPanel.UnsavedChanged)
    def _unsaved_changed(self) -> None:
        unsaved = self.preview.unsaved_paths
        if unsaved != self.browser.list.unsaved:
            self.browser.list.unsaved = unsaved
            self.browser.list.refresh()

    def action_move_list(self, by: int) -> None:
        self.browser.list.action_move(by)

    def _edit(self) -> bool:
        """Put the cursor in the preview, if it's showing text."""
        if self.preview.entry != self.browser.list.current:
            self.preview.show(self.browser.list.current)
        if not self.preview.editor.display:
            return False
        self.preview.editor.focus()
        return True

    @on(FileList.RenameRequested)
    def _rename(self, event: FileList.RenameRequested) -> None:
        old, new_name = event.entry.path, event.new_name
        if new_name == event.entry.name:
            self.browser.list.finish_rename()
            return
        try:
            new = files.rename(event.entry, new_name)
        except (OSError, ValueError) as error:
            # Leave the field open so the name can be corrected.
            self.say(getattr(error, "strerror", None) or str(error), theme.ERROR)
            return
        self.preview.path_renamed(old, new)
        self.browser.path_renamed(old, new)
        self.browser.list.finish_rename()
        self.browser.reload(new, keep_visible=True)
        self._unsaved_changed()
        self.say(f"Renamed to {new.name}")

    @on(FileList.TrashRequested)
    def _trash(self, event: FileList.TrashRequested) -> None:
        path = event.entry.path
        unsaved = self.preview.unsaved_inside(path)
        if not unsaved:
            self._move_to_trash(path)
            return
        listed = ", ".join(printable(p.name) for p in unsaved[:3])
        if len(unsaved) > 3:
            listed += f" and {len(unsaved) - 3} more"
        self.push_screen(
            Question(f"Your unsaved changes will be lost: {listed}", ("t", "move to Trash anyway")),
            lambda answer: self._move_to_trash(path) if answer else None,
        )

    def _move_to_trash(self, path: Path) -> None:
        def work() -> None:
            self.call_from_thread(moved, files.move_to_trash(path))

        def moved(problem: str) -> None:
            if problem:
                self.say(f"Can't move {path.name} to the Trash: {problem}", theme.ERROR)
                return
            self.preview.forget(path)
            self.browser.contents_changed()
            self.say(f"Moved {path.name} to the Trash")

        self.run_worker(work, thread=True)

    def action_zoom(self, step: int) -> None:
        if not iterm.available():
            self.say("Zoom with your terminal's own shortcut, usually cmd + or -", theme.HOTKEY)
            return
        try:
            size = iterm.zoom(step)
        except OSError as error:
            self.say(f"Can't zoom: {error.strerror or error}", theme.ERROR)
            return
        self.say(f"Text size {size:g}" if size else "Can't zoom: unknown font size")

    # --- saving and quitting ---

    def action_save(self) -> None:
        preview = self.preview
        if len(self.screen_stack) > 1 or preview.file is None:
            return
        name = preview.file.path.name
        if preview.file.read_only:
            self.say(f"Can't save {name}: {preview.file.read_only}", theme.ERROR)
        elif preview.changed_on_disk():
            self.push_screen(
                Question(
                    f"{printable(name)} was changed by another program since you opened it.",
                    ("o", "overwrite it"),
                ),
                lambda answer: self._try_save(preview.save, f"Saved {name}") if answer else None,
            )
        else:
            self._try_save(preview.save, f"Saved {name}")

    def _try_save(self, save: Callable[[], None], done: str) -> bool:
        try:
            save()
        except UnicodeEncodeError as error:
            bad = error.object[error.start]
            self.say(
                f"Not saved: this file's {error.encoding} encoding has no “{bad}”", theme.ERROR
            )
        except OSError as error:
            self.say(f"Not saved: {error.strerror or error}", theme.ERROR)
        else:
            self.say(done)
            self.browser.contents_changed()
            return True
        return False

    async def action_copy_or_close(self) -> None:
        """Ctrl+C closes nook, except that with text selected it copies, or there'd be no way to."""
        editor = self.preview.editor
        if editor.has_focus and editor.selected_text:
            editor.action_copy()
            self.say("Copied")
        elif len(self.screen_stack) == 1 and self.screen.get_selected_text():
            self.screen.action_copy_text()
            self.say("Copied")
        else:
            if isinstance(self.screen, SortMenu):
                self.pop_screen()
            await self.action_quit()

    async def action_quit(self) -> None:
        if len(self.screen_stack) > 1:
            return
        unsaved = sorted(self.preview.unsaved_paths)
        if not unsaved:
            self.exit()
            return
        question = "Unsaved changes:\n" + "".join(f"\n  {printable(p.name)}" for p in unsaved[:10])
        if len(unsaved) > 10:
            question += f"\n  and {len(unsaved) - 10} more"
        if conflicts := self.preview.conflicts():
            names = ", ".join(printable(path.name) for path in conflicts[:3])
            question += f"\n\nSaving will overwrite newer versions on disk of: {names}"

        def answered(answer: str | None) -> None:
            if answer == "d" or (answer == "s" and self._try_save(self.preview.save_all, "Saved")):
                self.exit()

        self.push_screen(Question(question, ("s", "save all"), ("d", "discard")), answered)
