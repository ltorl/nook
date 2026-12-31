from __future__ import annotations

from textual.screen import ModalScreen

from nook.pointer import PointerScreen


class Dialog(PointerScreen, ModalScreen[str]):
    """A pop-up with the panels dimmed behind it. Gives back a key, or "" if cancelled."""
