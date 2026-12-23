import queue
import threading
import tkinter as tk


STATE_STYLES = {
    "IDLE": ("● LUMI: Ready (\"Alexa\")", "#1e293b", "#4ade80"),
    "WAKE_DETECTED": ("🎤 LUMI: Listening...", "#1d4ed8", "#ffffff"),
    "LISTENING": ("🎤 LUMI: Listening...", "#1d4ed8", "#ffffff"),
    "TRANSCRIBING": ("🧠 LUMI: Transcribing...", "#b45309", "#ffffff"),
    "THINKING": ("🧠 LUMI: Thinking...", "#b45309", "#ffffff"),
    "VALIDATING": ("🛡 LUMI: Checking...", "#475569", "#ffffff"),
    "CONFIRMING": ("❓ LUMI: Say Yes / No", "#7e22ce", "#ffffff"),
    "EXECUTING": ("⚡ LUMI: Executing...", "#047857", "#ffffff"),
    "SPEAKING": ("🔊 LUMI: Speaking...", "#0f766e", "#ffffff"),
    "PAUSED": ("⏸ LUMI: Paused", "#374151", "#d1d5db"),
}


class LumiStatusOverlay:
    """
    Lightweight, always-on-top floating status pill with Pause/Resume and Stop
    controls so the user can always see and control LUMI even when the terminal is hidden.
    """

    def __init__(self, listening_enabled: threading.Event = None, on_toggle_callback=None, on_exit_callback=None):
        self._queue: queue.Queue[str] = queue.Queue()
        self._running = True
        self.listening_enabled = listening_enabled
        self.on_toggle_callback = on_toggle_callback
        self.on_exit_callback = on_exit_callback

    def set_state(self, state_name: str):
        """Thread-safe state update pushed to the tkinter UI loop."""
        if self._running:
            self._queue.put(state_name)

    def stop(self):
        self._running = False

    def run_detached(self):
        threading.Thread(target=self._run_ui, daemon=True).start()

    def _toggle_listening(self):
        if self.listening_enabled is None:
            return
        if self.listening_enabled.is_set():
            self.listening_enabled.clear()
            self.set_state("PAUSED")
            print("\n[Status Overlay] ⏸️ LUMI Listening PAUSED.")
        else:
            self.listening_enabled.set()
            self.set_state("IDLE")
            print("\n[Status Overlay] ▶️ LUMI Listening RESUMED.")
        if self.on_toggle_callback:
            self.on_toggle_callback()

    def _exit_app(self):
        print("\n[Status Overlay] Exiting LUMI...")
        self.stop()
        if self.on_exit_callback:
            self.on_exit_callback()

    def _run_ui(self):
        try:
            root = tk.Tk()
            root.overrideredirect(True)
            root.attributes("-topmost", True)
            root.attributes("-alpha", 0.92)

            text, bg, fg = STATE_STYLES["IDLE"]
            root.configure(bg=bg)

            frame = tk.Frame(root, bg=bg)
            frame.pack(padx=6, pady=4)

            label = tk.Label(
                frame,
                text=text,
                bg=bg,
                fg=fg,
                font=("Segoe UI", 10, "bold"),
                padx=8,
                pady=2,
            )
            label.pack(side=tk.LEFT)

            pause_btn = tk.Button(
                frame,
                text="⏸",
                command=self._toggle_listening,
                bg="#334155",
                fg="#ffffff",
                activebackground="#475569",
                activeforeground="#ffffff",
                relief=tk.FLAT,
                font=("Segoe UI", 9, "bold"),
                padx=6,
                pady=1,
                cursor="hand2",
            )
            pause_btn.pack(side=tk.LEFT, padx=(4, 2))

            stop_btn = tk.Button(
                frame,
                text="✕",
                command=self._exit_app,
                bg="#991b1b",
                fg="#ffffff",
                activebackground="#dc2626",
                activeforeground="#ffffff",
                relief=tk.FLAT,
                font=("Segoe UI", 9, "bold"),
                padx=6,
                pady=1,
                cursor="hand2",
            )
            stop_btn.pack(side=tk.LEFT, padx=(2, 2))

            root.update_idletasks()
            screen_w = root.winfo_screenwidth()
            win_w = root.winfo_reqwidth()
            x = max(0, screen_w - win_w - 20)
            y = 18
            root.geometry(f"+{x}+{y}")

            def poll_queue():
                if not self._running:
                    root.destroy()
                    return
                try:
                    while True:
                        state_name = self._queue.get_nowait()
                        new_text, new_bg, new_fg = STATE_STYLES.get(state_name, STATE_STYLES["IDLE"])
                        root.configure(bg=new_bg)
                        frame.configure(bg=new_bg)
                        label.configure(text=new_text, bg=new_bg, fg=new_fg)
                        is_paused = (
                            state_name == "PAUSED"
                            or (self.listening_enabled is not None and not self.listening_enabled.is_set())
                        )
                        pause_btn.configure(text="▶" if is_paused else "⏸")
                        root.update_idletasks()
                        new_w = root.winfo_reqwidth()
                        new_x = max(0, root.winfo_screenwidth() - new_w - 20)
                        root.geometry(f"+{new_x}+{y}")
                except queue.Empty:
                    pass
                root.after(80, poll_queue)

            root.after(80, poll_queue)
            root.mainloop()
        except Exception as e:
            print(f"[Status Overlay] Could not initialize floating indicator: {e}")
