"""Colours: superfile's catppuccin-mocha theme, plus syntax highlighting to match."""

from __future__ import annotations

from pygments.token import (
    Comment,
    Generic,
    Keyword,
    Literal,
    Name,
    Number,
    Operator,
    Punctuation,
    String,
    _TokenType,
)
from rich.style import Style
from textual.widgets.text_area import TextAreaTheme

BG = "#1e1e2e"
STRIPE = "#26263a"
FG = "#a6adc8"
TEXT = "#cdd6f4"
DIM = "#6c7086"
BORDER = "#6c7086"
BORDER_ACTIVE = "#b4befe"
HEADER_ICON = "#a6e3a1"
HEADER_PATH = "#89b5fa"
SELECTED = "#98d0fd"
CURSOR = "#f5e0dc"
UNSAVED = "#fab387"
ERROR = "#f38ba8"
SUCCESS = "#a6e3a1"
HOTKEY = "#89dceb"

_SYNTAX: dict[_TokenType, Style] = {
    Comment: Style(color="#7f849c", italic=True),
    Comment.Preproc: Style(color="#f5c2e7"),
    Keyword: Style(color="#cba6f7"),
    Keyword.Constant: Style(color="#fab387"),
    Keyword.Type: Style(color="#f9e2af"),
    Operator: Style(color="#89dceb"),
    Operator.Word: Style(color="#cba6f7"),
    Punctuation: Style(color="#9399b2"),
    Literal: Style(color="#fab387"),
    Number: Style(color="#fab387"),
    String: Style(color="#a6e3a1"),
    String.Doc: Style(color="#7f849c", italic=True),
    String.Escape: Style(color="#f5c2e7"),
    String.Interpol: Style(color="#f5c2e7"),
    String.Regex: Style(color="#f5c2e7"),
    Name.Attribute: Style(color="#f9e2af"),
    Name.Builtin: Style(color="#f38ba8"),
    Name.Class: Style(color="#f9e2af"),
    Name.Constant: Style(color="#fab387"),
    Name.Decorator: Style(color="#fab387"),
    Name.Exception: Style(color="#f9e2af"),
    Name.Function: Style(color="#89b4fa"),
    Name.Label: Style(color="#74c7ec"),
    Name.Namespace: Style(color="#f9e2af"),
    Name.Tag: Style(color="#89b4fa"),
    Name.Variable: Style(color="#f2cdcd"),
    Generic.Heading: Style(color="#f38ba8", bold=True),
    Generic.Subheading: Style(color="#fab387", bold=True),
    Generic.Strong: Style(bold=True),
    Generic.Emph: Style(italic=True),
    Generic.Deleted: Style(color="#f38ba8"),
    Generic.Inserted: Style(color="#a6e3a1"),
}

EDITOR_THEME = TextAreaTheme(
    name="nook",
    base_style=Style(color=TEXT, bgcolor=BG),
    gutter_style=Style(color="#585b70", bgcolor=BG),
    cursor_style=Style(color=BG, bgcolor=CURSOR),
    cursor_line_style=Style(bgcolor="#2a2b3c"),
    cursor_line_gutter_style=Style(color=BORDER_ACTIVE, bgcolor="#2a2b3c"),
    bracket_matching_style=Style(bgcolor="#45475a", bold=True),
    selection_style=Style(bgcolor="#45475a"),
    syntax_styles={str(token): style for token, style in _SYNTAX.items()},
)


def style_name(token: _TokenType | None) -> str | None:
    """The nearest styled ancestor of a Pygments token, or None for plain text."""
    while token is not None:
        if token in _SYNTAX:
            return str(token)
        token = token.parent
    return None
