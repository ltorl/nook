import json
import os

import pytest
from textual.widgets import Input

from nook import iterm, pointer, settings, theme
from nook.app import NookApp, Question

SIZE = (120, 30)


@pytest.fixture(autouse=True)
def own_settings(tmp_path_factory, monkeypatch):
    """Keep tests away from the real settings file."""
    config = tmp_path_factory.mktemp("config")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    monkeypatch.setattr("nook.iterm.PROFILE_FILE", config / "iterm" / "nook.json")
    monkeypatch.delenv("TERM_PROGRAM", raising=False)


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "pkg" / "deep").mkdir(parents=True)
    (tmp_path / "pkg" / "mod.py").write_text("import os\n")
    (tmp_path / "app.py").write_text("def hi():\n    return 1\n")
    (tmp_path / "notes.txt").write_text("hello\n")
    (tmp_path / "pic.png").write_bytes(b"\x89PNG\0")
    return tmp_path


async def select(app, pilot, name):
    names = [entry.name for entry in app.browser.list.entries]
    app.browser.list.action_move(names.index(name) - app.browser.list.cursor)
    await pilot.pause()


async def test_first_item_is_previewed_and_folders_show_facts(folder):
    app = NookApp(folder)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause(0.6)
        facts = dict(app.preview._rows)
        assert facts["Kind"] == "Folder" and facts["Contains"] == "1 folder, 1 file"
        assert facts["Total size"] == "10 B in 1 file"
        assert not app.preview.editor.display


async def test_code_is_coloured(folder):
    app = NookApp(folder, folder / "app.py")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        assert app.preview.editor.language_name == "Python"
        assert (0, 3, "Token.Keyword") in app.preview.editor._highlights[0]


@pytest.mark.parametrize("key", ["super+s", "ctrl+s"])
async def test_edit_and_save(folder, key):
    app = NookApp(folder, folder / "notes.txt")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter", "O", "h", "space", "q")
        assert app.preview.unsaved
        assert app.browser.list.unsaved == {folder / "notes.txt"}
        await pilot.press(key)
        await pilot.pause()
        assert (folder / "notes.txt").read_text() == "Oh qhello\n"
        assert not app.preview.unsaved and not app.browser.list.unsaved


async def test_unsaved_edits_survive_moving_away_with_undo(folder):
    app = NookApp(folder, folder / "notes.txt")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter", "X", "escape")
        await select(app, pilot, "app.py")
        assert not app.preview.unsaved
        await select(app, pilot, "notes.txt")
        assert app.preview.editor.text == "Xhello\n" and app.preview.unsaved
        await pilot.press("enter", "ctrl+z")
        await pilot.pause()
        assert app.preview.editor.text == "hello\n" and not app.preview.unsaved


async def test_enter_keeps_indentation(folder):
    app = NookApp(folder, folder / "app.py")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter", "down", "end", "enter", "x")
        assert app.preview.editor.text == "def hi():\n    return 1\n    x\n"


async def test_rename_folder_keeps_edits_inside_it(folder):
    app = NookApp(folder / "pkg", folder / "pkg" / "mod.py")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter", "#", "escape", "left")
        await pilot.pause()
        assert app.browser.list.current.name == "pkg"
        await pilot.press("r")
        await pilot.pause()
        await pilot.press(*"lib", "enter")
        await pilot.pause()
        assert (folder / "lib" / "mod.py").exists() and not (folder / "pkg").exists()
        assert app.browser.list.current.name == "lib" and app.browser.list.has_focus
        assert app.preview.title.endswith("/lib")
        app.preview.save_all()
        assert (folder / "lib" / "mod.py").read_text() == "#import os\n"


async def test_renaming_a_file_selects_the_stem_and_refuses_clashes(folder):
    app = NookApp(folder, folder / "app.py")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("r")
        await pilot.pause()
        await pilot.press(*"main")
        field = app.browser.list.query_one(Input)
        assert field.value == "main.py"
        field.value = "notes.txt"
        await pilot.press("enter")
        await pilot.pause()
        assert app.browser.list.renaming and (folder / "app.py").exists()
        await pilot.press("escape")
        await pilot.pause()
        assert not app.browser.list.renaming and app.browser.list.has_focus


async def test_search_filters_and_updates_the_preview(folder):
    app = NookApp(folder)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("slash", *"notes")
        await pilot.pause()
        assert [e.name for e in app.browser.list.entries] == ["notes.txt"]
        assert app.preview.title.endswith("notes.txt")
        await pilot.press("escape")
        await pilot.pause()
        assert len(app.browser.list.entries) == 4


async def test_renamed_item_stays_visible_when_the_search_no_longer_matches(folder):
    app = NookApp(folder)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("slash", *"notes", "enter", "r")
        await pilot.pause()
        await pilot.press(*"todo", "enter")
        await pilot.pause()
        assert app.browser.list.current.name == "todo.txt"
        assert app.browser.search.value == ""


async def test_saving_over_someone_elses_change_asks_first(folder):
    app = NookApp(folder, folder / "notes.txt")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter", "X")
        (folder / "notes.txt").write_text("theirs, longer\n")
        await pilot.press("ctrl+s")
        assert isinstance(app.screen, Question)
        await pilot.press("escape")
        assert (folder / "notes.txt").read_text() == "theirs, longer\n"
        await pilot.press("ctrl+s", "o")
        await pilot.pause()
        assert (folder / "notes.txt").read_text() == "Xhello\n"


async def test_clean_file_follows_changes_on_disk(folder):
    app = NookApp(folder, folder / "notes.txt")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        (folder / "notes.txt").write_text("changed elsewhere\n")
        (folder / "new.txt").touch()
        await pilot.pause(1.3)
        assert app.preview.editor.text == "changed elsewhere\n"
        assert "new.txt" in [e.name for e in app.browser.list.entries]


async def test_quit_asks_about_unsaved_edits(folder):
    app = NookApp(folder, folder / "notes.txt")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter", "X", "escape", "q")
        assert isinstance(app.screen, Question)
        await pilot.press("escape")
        assert not isinstance(app.screen, Question)
        await pilot.press("q", "s")
        await pilot.pause()
    assert (folder / "notes.txt").read_text() == "Xhello\n"


async def test_going_up_and_back_remembers_the_place(folder):
    app = NookApp(folder / "pkg", folder / "pkg" / "mod.py")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("left")
        await pilot.pause()
        assert app.preview.title.endswith("/pkg")
        await pilot.press("enter")
        await pilot.pause()
        assert app.browser.list.current.name == "mod.py"


@pytest.fixture
def opened(monkeypatch):
    """What was handed to the default application, without launching any."""
    paths = []
    monkeypatch.setattr("nook.files.open_in_default_app", lambda path: paths.append(path) or "")
    return paths


def names(app):
    return [("  " * row.depth) + row.entry.name for row in app.browser.list.rows]


async def test_click_previews_and_double_click_opens(folder, opened):
    app = NookApp(folder)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.click("FileList", offset=(8, 2))
        await pilot.pause()
        assert app.preview.title.endswith("notes.txt") and app.preview.editor.text == "hello\n"
        assert app.browser.list.has_focus and not opened
        await pilot.click("FileList", offset=(8, 2), times=2)
        await pilot.pause(0.2)
        assert opened == [folder / "notes.txt"]
        await pilot.click("#editor", offset=(10, 0))
        assert app.preview.editor.has_focus
        await pilot.click("FileList", offset=(8, 0), times=2)
        await pilot.pause()
        assert app.browser.folder == folder / "pkg"
        await pilot.click("BrowserPanel", offset=(10, 1))
        await pilot.pause()
        assert app.browser.folder == folder and app.browser.list.current.name == "pkg"


async def test_enter_edits_text_and_opens_everything_else(folder, opened):
    app = NookApp(folder, folder / "pic.png")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter")
        await pilot.pause(0.2)
        assert opened == [folder / "pic.png"]
        await select(app, pilot, "notes.txt")
        await pilot.press("enter")
        assert app.preview.editor.has_focus and len(opened) == 1


async def test_tab_does_nothing_in_the_list(folder):
    app = NookApp(folder, folder / "notes.txt")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("tab")
        assert app.browser.list.has_focus
        await pilot.press("shift+tab")
        assert app.browser.list.has_focus


async def test_folder_dropdowns(folder):
    app = NookApp(folder)
    closed = ["pkg", "app.py", "notes.txt", "pic.png"]
    opened = ["pkg", "  deep", "  mod.py", *closed[1:]]
    async with app.run_test(size=SIZE) as pilot:
        assert names(app) == closed
        await pilot.click("FileList", offset=(2, 0))
        await pilot.pause()
        assert names(app) == opened and app.browser.folder == folder
        await pilot.click("FileList", offset=(2, 0))
        await pilot.pause()
        assert names(app) == closed
        await pilot.press("right", "right", "down")
        await pilot.pause()
        assert names(app) == opened and app.browser.list.current.name == "mod.py"
        assert app.preview.title.endswith("pkg/mod.py")
        await pilot.press("left")
        assert app.browser.list.current.name == "pkg"
        await pilot.press("left")
        await pilot.pause()
        assert names(app) == closed


async def test_renaming_an_open_dropdown_keeps_it_open(folder):
    app = NookApp(folder)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("right", "r")
        await pilot.pause()
        await pilot.press(*"zed", "enter")
        await pilot.pause()
        assert names(app)[:3] == ["zed", "  deep", "  mod.py"]


async def test_search_reaches_into_open_dropdowns(folder):
    app = NookApp(folder)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("right", "slash", *"mod")
        await pilot.pause()
        assert names(app) == ["pkg", "  mod.py"]


async def test_hidden_files_show_by_default(folder):
    (folder / ".hidden").touch()
    app = NookApp(folder)
    async with app.run_test(size=SIZE) as pilot:
        assert ".hidden" in names(app)
        await pilot.press("full_stop")
        await pilot.pause()
        assert ".hidden" not in names(app)


async def test_sizes_and_sorting_by_size(folder):
    (folder / "pkg" / "deep" / "big").write_bytes(b"x" * 5000)
    app = NookApp(folder)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause(0.4)
        sizes = {row.entry.name: row.size for row in app.browser.list.rows}
        assert sizes == {"pkg": "5.0 KB", "app.py": "23 B", "notes.txt": "6 B", "pic.png": "5 B"}
        await pilot.press("s", "down", "enter")
        await pilot.pause(0.3)
        assert names(app) == ["pkg", "app.py", "notes.txt", "pic.png"]
        await pilot.press("s", "enter")  # the same again turns it around
        await pilot.pause(0.3)
        assert names(app) == ["pic.png", "notes.txt", "app.py", "pkg"]
        assert app.browser.list.cursor == 0


async def test_sorting_by_dates(folder, monkeypatch):
    order = ["notes.txt", "pkg", "pic.png", "app.py"]
    for age, name in enumerate(order):
        os.utime(folder / name, (1e9 - age, 1e9 - age))
    dates = {folder / name: 100.0 - i for i, name in enumerate(["pic.png", "pkg"])}
    monkeypatch.setattr("nook.sorting.opened_times", lambda p: {x: dates.get(x) for x in p})
    monkeypatch.setattr("nook.sorting.added_time", lambda path: float(len(path.name)))
    app = NookApp(folder)
    async with app.run_test(size=SIZE) as pilot:
        app.browser._sort_chosen("changed")
        await pilot.pause()
        assert names(app) == order
        app.browser._sort_chosen("added")
        await pilot.pause()
        assert names(app) == ["notes.txt", "pic.png", "app.py", "pkg"]
        app.browser._sort_chosen("opened")
        await pilot.pause(0.3)
        assert names(app) == ["pic.png", "pkg", "app.py", "notes.txt"]


async def test_saving_updates_the_size_without_losing_the_cursor(folder):
    app = NookApp(folder, folder / "notes.txt")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter", "end", "!", "!", "ctrl+s")
        await pilot.pause()
        assert app.browser.list.current_row.size == "8 B"
        assert app.preview.editor.cursor_location == (0, 7) and app.preview.editor.has_focus


async def test_panels_stay_visible_behind_the_sort_menu(folder):
    app = NookApp(folder)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("s")
        await pilot.pause()
        assert app.screen.styles.background.a < 1
        await pilot.press("escape")
        assert app.browser.list.has_focus and app.browser.sort == "name"


async def test_the_pointer_shows_what_the_mouse_can_do(folder, monkeypatch):
    app = NookApp(folder, folder / "notes.txt")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()

        async def over(widget, x, y):
            await pilot.hover(widget, offset=(x, y))
            return app.screen._pointer_shape

        assert await over("FileList", 8, 1) == "pointer"
        assert await over("FileList", 8, 15) == "default"
        assert await over("#search", 5, 0) == "text"
        assert await over("BrowserPanel", 10, 1) == "pointer"
        assert await over("BrowserPanel", 10, 0) == "default"
        assert await over("BrowserPanel", 10, app.browser.size.height - 1) == "pointer"
        assert await over("#editor", 10, 0) == "text"
        assert await over("#editor", 0, 0) == "default"
        assert await over("PreviewPanel", 10, 1) == "default"
        assert await over("PreviewPanel", 0, 9) == "ew-resize"
        assert await over("BrowserPanel", app.browser.size.width - 1, 1) == "ew-resize"
        assert await over("BrowserPanel", 0, 9) == "default"


def test_iterm_gets_the_pointer_names_it_understands(monkeypatch):
    monkeypatch.setenv("TERM_PROGRAM", "iTerm.app")
    assert [pointer.shape_name(s) for s in ("default", "pointer", "text")] == [
        "left_ptr",
        "hand2",
        "xterm",
    ]
    monkeypatch.setenv("TERM_PROGRAM", "ghostty")
    assert pointer.shape_name("pointer") == "pointer"


async def test_rows_alternate_between_two_backgrounds(folder):
    app = NookApp(folder)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        area = app.browser.list.region
        strips = app.screen._compositor.render_strips()
        colours = []
        for y in range(area.y, area.y + 5):
            row = strips[y].crop(area.x, area.right)
            (colour,) = {style.bgcolor.name for _, style, _ in row}  # one colour, edge to edge
            colours.append(colour)
        assert colours == [theme.BG, theme.STRIPE, theme.BG, theme.STRIPE, theme.BG]


async def test_sort_is_remembered(folder):
    app = NookApp(folder)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("s", "down", "enter")
        await pilot.press("s", "enter")
        await pilot.pause()
    again = NookApp(folder)
    async with again.run_test(size=SIZE) as pilot:
        await pilot.pause(0.3)
        assert (again.browser.sort, again.browser.backwards) == ("size", True)
        assert names(again)[0] == "pic.png"


@pytest.mark.parametrize("content", ["", "not json", "[]", '{"sort": "x", "backwards": 1}'])
def test_damaged_settings_fall_back_to_name(content):
    settings.settings_file().parent.mkdir(parents=True)
    settings.settings_file().write_text(content)
    assert settings.load_sort() == ("name", False)


@pytest.mark.parametrize("keys", [(), ("slash", "x"), ("r",), ("s",), ("enter", "up")])
async def test_ctrl_c_closes_from_anywhere(folder, keys):
    app = NookApp(folder, folder / "notes.txt")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press(*keys)
        await pilot.pause()
        await pilot.press("ctrl+c")
        await pilot.pause()
        assert app._exit


async def test_ctrl_c_copies_a_selection_and_never_drops_edits(folder):
    app = NookApp(folder, folder / "notes.txt")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter", "shift+right", "shift+right", "ctrl+c")
        assert app.clipboard == "he" and not app._exit
        await pilot.press("left", "X", "ctrl+c")
        await pilot.pause()
        assert isinstance(app.screen, Question) and not app._exit
        await pilot.press("ctrl+c")
        await pilot.pause()
        assert isinstance(app.screen, Question) and not app._exit


@pytest.fixture
def trash(monkeypatch, tmp_path_factory):
    """A stand-in for the real Trash. Returns the names moved there."""
    names, bin_ = [], tmp_path_factory.mktemp("trash")

    def move(path):
        names.append(path.name)
        path.rename(bin_ / f"{len(names)}-{path.name}")
        return ""

    monkeypatch.setattr("nook.files.move_to_trash", move)
    return names


async def test_backspace_trashes_one_item_even_when_held(folder, trash):
    app = NookApp(folder, folder / "app.py")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press(*["backspace"] * 5)
        await pilot.pause(0.2)
        assert trash == ["app.py"] and names(app) == ["pkg", "notes.txt", "pic.png"]
        assert app.browser.list.current.name == "notes.txt"
        assert app.preview.title.endswith("notes.txt") and app.browser.folder == folder
        await pilot.pause(0.7)
        await pilot.press("backspace")
        await pilot.pause(0.2)
        assert trash == ["app.py", "notes.txt"]


async def test_backspace_while_typing_only_edits_text(folder, trash):
    app = NookApp(folder, folder / "notes.txt")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("slash", "n", "backspace", "backspace", "escape")
        await pilot.press("r")
        await pilot.pause()
        await pilot.press("backspace", "backspace", "escape")
        await pilot.pause()
        await pilot.press("enter", "X", "backspace", "backspace")
        await pilot.pause(0.1)
        assert not trash and len(app.browser.list.rows) == 4


async def test_trashing_unsaved_edits_asks_first(folder, trash):
    app = NookApp(folder / "pkg", folder / "pkg" / "mod.py")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("enter", "X", "escape", "left")
        await pilot.pause()
        assert app.browser.list.current.name == "pkg"
        await pilot.press("backspace")
        await pilot.pause()
        assert isinstance(app.screen, Question) and not trash
        await pilot.press("escape")
        await pilot.pause(0.7)
        assert not trash and app.preview.unsaved_paths
        await pilot.press("backspace")
        await pilot.pause()
        await pilot.press("t")
        await pilot.pause(0.2)
        assert trash == ["pkg"] and not app.preview.unsaved_paths


async def test_failing_to_trash_keeps_everything(folder, monkeypatch):
    monkeypatch.setattr("nook.files.move_to_trash", lambda path: "no")
    app = NookApp(folder, folder / "notes.txt")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("backspace")
        await pilot.pause(0.2)
        assert len(app.browser.list.rows) == 4 and app.browser.list.current.name == "notes.txt"


async def test_zoom_changes_the_iterm_profile_and_is_remembered(folder, monkeypatch):
    parent = {"Normal Font": "Monaco 12", "Keyboard Map": {"mine": {}}}
    monkeypatch.setattr("nook.iterm._read_profile", lambda name: parent)
    for name, value in {"TERM_PROGRAM": "iTerm.app", "ITERM_PROFILE": "Default"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("TMUX", raising=False)

    def profile():
        return json.loads(iterm.PROFILE_FILE.read_text())["Profiles"][0]

    iterm.install()
    assert "Normal Font" not in profile() and "mine" in profile()["Keyboard Map"]
    app = NookApp(folder)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("s", "down", "enter")
        await pilot.press(*["ctrl+equals_sign"] * 3, "ctrl+minus")
        await pilot.pause()
    assert profile()["Normal Font"] == "Monaco 14"
    assert settings.load_zoom() == 2 and settings.load_sort() == ("size", False)
    iterm.install()  # running the setup again keeps it
    assert profile()["Normal Font"] == "Monaco 14"
    assert [p.name for p in iterm.PROFILE_FILE.parent.iterdir()] == ["nook.json"]
    for _ in range(20):
        size = iterm.zoom(-1)
    assert size == iterm.SMALLEST
    assert iterm.zoom(0) == 12 and "Normal Font" not in profile()


async def test_zoom_elsewhere_only_gives_a_hint(folder):
    app = NookApp(folder)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("ctrl+equals_sign")
        assert settings.load_zoom() == 0 and not iterm.PROFILE_FILE.exists()


async def drag(pilot, start, *stops):
    await pilot.mouse_down(offset=start)
    for stop in stops:
        await pilot.hover(offset=stop)
    await pilot.mouse_up(offset=stops[-1])
    await pilot.pause()


async def test_dragging_the_border_resizes_and_is_remembered(folder):
    app = NookApp(folder, folder / "notes.txt")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()

        def widths():
            return app.browser.size.width, app.preview.size.width

        assert widths() == (48, 72)
        await drag(pilot, (47, 9), (55, 9), (67, 12))
        assert widths() == (68, 52)
        assert app.browser.list.has_focus and app.mouse_captured is None
        await pilot.hover(offset=(30, 9))
        assert widths() == (68, 52)
        await drag(pilot, (68, 9), (58, 9))  # the preview's side of the border
        assert widths() == (58, 62)
        await pilot.resize_terminal(240, 30)
        await pilot.pause()
        assert widths() == (116, 124)
    app = NookApp(folder)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        assert app.browser.size.width == 58
        await pilot.double_click(offset=(57, 9))
        await pilot.pause()
        assert app.browser.size.width == 48
    assert settings.load_split() == settings.DEFAULT_SPLIT


async def test_dragging_the_border_stops_before_a_panel_disappears(folder):
    app = NookApp(folder)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        await drag(pilot, (47, 9), (119, 9))
        assert app.preview.size.width == 20
        # Along the path at the top and the bottom edge, which are for clicking too.
        await drag(pilot, (99, 1), (3, 1))
        assert app.browser.size.width == 20 and app.browser.folder == folder
        await drag(pilot, (19, app.browser.size.height - 1), (5, app.browser.size.height - 1))
        assert len(app.screen_stack) == 1
        assert settings.load_split() == round(20 / 120, 4)
        await pilot.resize_terminal(30, 30)
        await pilot.pause()
        assert app.browser.size.width == app.preview.size.width == 15


@pytest.mark.parametrize("split", ["wide", 7.5, True, None, -1])
def test_an_unusable_saved_width_is_ignored(split):
    settings._save(split=split)
    assert settings.load_split() == settings.DEFAULT_SPLIT


async def test_a_big_file_is_wrapped_once_after_resizing(folder, monkeypatch):
    (folder / "big.txt").write_text(("word " * 30 + "\n") * 3000)
    app = NookApp(folder, folder / "big.txt")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause(0.5)
        editor, wraps = app.preview.editor, []
        wrap = editor.wrapped_document.wrap
        monkeypatch.setattr(
            editor.wrapped_document, "wrap", lambda *a, **k: (wraps.append(a), wrap(*a, **k))
        )
        before = editor.wrapped_document.height
        for width in (118, 110, 100, 90):
            await pilot.resize_terminal(width, 30)
        await pilot.pause(0.6)
        assert editor.wrapped_document._width == editor.wrap_width
        assert editor.wrapped_document.height > before
        assert len(wraps) < 4

        await select(app, pilot, "app.py")  # code isn't wrapped, so there's nothing to redo
        wraps.clear()
        monkeypatch.setattr(editor.wrapped_document, "wrap", lambda *a, **k: wraps.append(a))
        await pilot.resize_terminal(120, 30)
        await pilot.pause(0.3)
        assert not wraps
