import sys
import os

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from pipeline.lumi_pipeline import LumiPipeline
from ui.tray_icon import LumiTrayIcon

def main():
    print("==================================================")
    print("      LUMI — Offline Voice Automation Agent       ")
    print("==================================================")

    pipeline = LumiPipeline()

    # Launch System Tray Icon in background
    tray = LumiTrayIcon(
        listening_enabled=pipeline.listening_enabled,
        on_exit_callback=lambda: os._exit(0)
    )
    tray.run_detached()
    print("[System Tray] Tray icon initialized (check bottom-right taskbar).")

    pipeline.run_voice_loop()

if __name__ == "__main__":
    main()

    
# Main Voice Entry Point