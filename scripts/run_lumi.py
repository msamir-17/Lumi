import sys
import os

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from pipeline.lumi_pipeline import LumiPipeline
from ui.tray_icon import LumiTrayIcon
from ui.status_overlay import LumiStatusOverlay

def main():
    print("==================================================")
    print("      LUMI — Offline Voice Automation Agent       ")
    print("==================================================")

    pipeline = LumiPipeline()

    def shutdown():
        overlay.stop()
        os._exit(0)

    tray = LumiTrayIcon(
        listening_enabled=pipeline.listening_enabled,
        on_exit_callback=shutdown,
    )

    overlay = LumiStatusOverlay(
        listening_enabled=pipeline.listening_enabled,
        on_toggle_callback=tray.sync_state,
        on_exit_callback=shutdown,
    )
    tray.on_toggle_callback = lambda: overlay.set_state(
        "IDLE" if pipeline.listening_enabled.is_set() else "PAUSED"
    )
    pipeline.on_state_change = overlay.set_state

    overlay.run_detached()
    print("[Status Overlay] Floating status pill initialized (top-right corner).")
    tray.run_detached()
    print("[System Tray] Tray icon initialized (check bottom-right taskbar).")

    pipeline.run_voice_loop()

if __name__ == "__main__":
    main()

    
# Main Voice Entry Point