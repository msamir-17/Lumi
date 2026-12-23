import threading
import pystray
from PIL import Image, ImageDraw

class LumiTrayIcon:
    """
    A minimal system tray icon visible only while LUMI is running.
    Allows toggling voice listening on/off and cleanly exiting.
    """
    def __init__(self, listening_enabled: threading.Event, on_exit_callback=None, on_toggle_callback=None):
        self.listening_enabled = listening_enabled
        self.on_exit_callback = on_exit_callback
        self.on_toggle_callback = on_toggle_callback
        self.icon = pystray.Icon(
            "LUMI",
            self._make_image(active=True),
            "LUMI — Listening",
            menu=pystray.Menu(
                pystray.MenuItem(
                    lambda item: "Pause Listening" if self.listening_enabled.is_set() else "Resume Listening",
                    self._toggle
                ),
                pystray.MenuItem("Exit LUMI", self._exit)
            )
        )

    def _make_image(self, active: bool) -> Image.Image:
        """
        Draws a simple status indicator:
        Green = Listening, Gray = Paused.
        """
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        fill_color = "#2ecc71" if active else "#95a5a6"  # Emerald green vs Gray
        draw.ellipse((8, 8, 56, 56), fill=fill_color)
        return img

    def sync_state(self):
        """Syncs tray icon color and tooltip with listening_enabled."""
        active = self.listening_enabled.is_set()
        self.icon.icon = self._make_image(active=active)
        self.icon.title = "LUMI — Listening" if active else "LUMI — Paused"

    def _toggle(self, icon, item):
        if self.listening_enabled.is_set():
            self.listening_enabled.clear()
            print("\n[Tray Icon] ⏸️ LUMI Listening PAUSED.")
        else:
            self.listening_enabled.set()
            print("\n[Tray Icon] ▶️ LUMI Listening RESUMED.")
        self.sync_state()
        if self.on_toggle_callback:
            self.on_toggle_callback()

    def _exit(self, icon, item):
        print("\n[Tray Icon] Exiting LUMI from system tray...")
        icon.stop()
        if self.on_exit_callback:
            self.on_exit_callback()

    def run_detached(self):
        """Runs the system tray icon loop in a background daemon thread."""
        threading.Thread(target=self.icon.run, daemon=True).start()