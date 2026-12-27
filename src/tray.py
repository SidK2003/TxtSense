"""Native Windows quick actions. Tk windows are opened through the UI queue."""

import threading
from typing import Callable

from PIL import Image, ImageDraw, ImageOps
import pystray

from .app_icon import load_app_icon
from .branding import APP_NAME
from .windows_theme import prefer_dark_menus


MODES = {"float_button": "Show buttons", "instant": "Auto-explain", "paused": "Shortcuts only"}


def _create_tray_image(
    paused: bool = False, instant_explain: bool = False
) -> Image.Image:
    """Show the app icon with a visual cue for the current lookup mode."""
    icon = load_app_icon().resize((64, 64), Image.Resampling.LANCZOS)
    if paused:
        muted_icon = ImageOps.grayscale(icon).convert("RGBA")
        muted_icon.putalpha(icon.getchannel("A"))
        return muted_icon
    if instant_explain:
        ImageDraw.Draw(icon).ellipse((48, 4, 61, 17), fill="#FBBF24", outline="#202326", width=2)
    return icon


class TrayController:
    def __init__(
        self, *, get_mode: Callable[[], str], select_mode: Callable[[str], None],
        ai_status: Callable[[], str], open_settings: Callable[[], None],
        open_saved_terms: Callable[[], None], on_exit: Callable[[], None],
    ) -> None:
        self._get_mode = get_mode
        self._ai_status = ai_status
        self._icon: pystray.Icon | None = None
        self._ready_event = threading.Event()
        self._stopped_event = threading.Event()
        self._mode = get_mode()

        def choice(mode):
            return pystray.MenuItem(
                MODES[mode], lambda: select_mode(mode),
                checked=lambda _: get_mode() == mode, radio=True,
            )

        self._menu = pystray.Menu(
            pystray.MenuItem("Open settings", lambda: open_settings(), default=True),
            pystray.MenuItem("Saved terms", lambda: open_saved_terms()),
            pystray.MenuItem("Selection mode", pystray.Menu(*(choice(mode) for mode in MODES))),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(f"Exit {APP_NAME}", lambda: on_exit()),
        )

    def _title(self) -> str:
        return f"{APP_NAME} · {MODES[self._mode]} · {self._ai_status()}"

    def _image(self) -> Image.Image:
        return _create_tray_image(paused=self._mode == "paused", instant_explain=self._mode == "instant")

    def start(self) -> None:
        if self._icon is not None:
            return
        prefer_dark_menus()
        self._ready_event.clear()
        self._stopped_event.clear()
        self._mode = self._get_mode()
        self._icon = pystray.Icon(
            name="QuickMeaningFinder", icon=self._image(), title=self._title(), menu=self._menu,
        )
        self._icon.run_detached(setup=self._on_icon_setup)

    def _on_icon_setup(self, icon: pystray.Icon) -> None:
        """Called by pystray once the Win32 notification icon handle is registered."""
        icon.visible = True
        self._ready_event.set()

    def notify(self, message: str, title: str = APP_NAME) -> None:
        """Show a non-blocking Windows tray toast notification safely."""

        def _send() -> None:
            if not self._ready_event.wait(timeout=5.0):
                return
            if self._stopped_event.is_set():
                return
            icon = self._icon
            if icon is None:
                return
            try:
                icon.notify(message, title=title)
            except Exception:
                pass

        threading.Thread(target=_send, name="TrayNotify", daemon=True).start()

    def refresh(self) -> None:
        icon = self._icon
        if icon is None or self._stopped_event.is_set():
            return
        mode = self._get_mode()
        if mode != self._mode:
            self._mode = mode
            icon.icon = self._image()
            icon.update_menu()
        title = self._title()
        if title != icon.title:
            icon.title = title

    def stop(self) -> None:
        """Remove the tray icon cleanly on shutdown."""
        self._stopped_event.set()
        self._ready_event.set()
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:
                pass
            self._icon = None
