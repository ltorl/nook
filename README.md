# nook

A two-pane terminal file browser: the folder on the left, an editable preview on the right.
Icons and colours come from [superfile](https://github.com/yorukot/superfile).

## Install

For macOS, with [uv](https://docs.astral.sh/uv/):

```sh
uv tool install git+https://github.com/ltorl/nook
```

No uv yet? With Homebrew: `brew install uv && uv tool install git+https://github.com/ltorl/nook`

Then run `nook`, or `nook ~/some/folder`.

- **Icons** need a [Nerd Font](https://www.nerdfonts.com).
- **iTerm2:** run `nook --setup-iterm` once to make `Cmd+S`, zooming and the icons work.
- **Moving to the Trash** needs macOS 15 or later.
- **Update** with `uv tool upgrade nook`, remove with `uv tool uninstall nook`.

## Preview

- Code and text are coloured and can be edited in place.
- Folders, archives and other binary files show their metadata.
- Moving to another file keeps your unsaved edits; those files are marked with ●, and quitting
  asks what to do with them.
- Files over 2 MB, files you can't write to, and files with mixed line endings are read-only.

## Files

- **Mouse:** click to preview, double-click to open: folders open in nook, files in their default
  app. Click a folder's arrow to show its contents in place, the path at the top to go up a folder,
  and the bottom edge to change the sorting.
- **Panel widths:** drag the border between the two panels; double-click it for the original widths.
  Your choice is remembered.
- **Sorting:** by name, size, recently changed, recently added or recently opened. Picking the
  current order again reverses it. Your choice is remembered, in `~/.config/nook/settings.json`. "Added" and "opened" are the dates Finder shows, so files nothing
  has recorded opening come last.
- **Sizes:** folder sizes are filled in from the background. `--` means not measured: links, and
  Desktop, Documents, Library and similar when seen from your home folder, because measuring those
  makes macOS ask for permission.
- **Mouse pointer:** a hand over things you can click, an I-beam over text, a double
  arrow over the border you can drag, an arrow elsewhere.
- Hidden files are shown unless you turn them off.

## Keys

| Files | |
| --- | --- |
| `↑` `↓` / `j` `k` | move |
| `enter` | open a folder, edit a text file, open anything else in its app |
| `o` | open in the default app (folders open in Finder) |
| `→` / `l` | open a folder's dropdown |
| `←` / `h` | close the dropdown, or go up |
| `backspace` | move to the Trash (put it back from Finder); holding the key trashes only one |
| `s` | sort |
| `r` / `F2` | rename (folder or file) |
| `/` | search this folder and its open dropdowns |
| `.` | hide or show hidden files |
| `ctrl` `+` / `ctrl` `-` / `ctrl` `0` | zoom in, out, reset; remembered (iTerm2, `cmd` works too) |
| `ctrl+c` / `q` | close |

| Editor | |
| --- | --- |
| `Cmd+S` / `Ctrl+S` | save |
| `esc` | back to the files |
| `ctrl+c` | copy if text is selected, otherwise close |
| `Ctrl+Z` / `Ctrl+Y` | undo / redo |

Click the preview to start editing.

## Cmd+S

Most terminals keep Cmd+S for themselves. Ghostty and kitty pass it on. For iTerm2,
`nook --setup-iterm` adds a separate profile that nook switches to while it runs; your own profile
isn't changed. The same profile takes the icons from Symbols Nerd Font if your font has none.
Elsewhere, including Terminal.app and tmux, use `Ctrl+S`.

## Development

```sh
uv run pytest
```
