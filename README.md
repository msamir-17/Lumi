# LUMI — Local Windows Voice Assistant

LUMI is a **100% local, privacy-first Windows voice assistant** that runs offline on your machine. It listens for a wake word, transcribes your speech locally, routes commands through a deterministic fast-path or a local LLM (Ollama), validates every action against a strict security firewall, and executes desktop, browser, media, and file operations.

---

## Key Features

- **Offline Voice Pipeline**:
  - **Wake Word Detection**: Uses `openwakeword` (`alexa` model) to stay idle until triggered.
  - **Voice Activity Detection (VAD)**: Automatically captures your spoken command and stops when you finish speaking.
  - **Local Speech-to-Text**: Uses `faster-whisper` (`small`, `int8` on CPU) with Silero VAD filtering.
  - **Offline Text-to-Speech**: Hybrid **Piper** neural TTS (when local `.onnx` voice model is present) with automatic Windows SAPI5 (`pyttsx3`) fallback and background speech queue.
- **Hybrid Intent Routing (Fast-Path + Local LLM)**:
  - **Deterministic Fast-Path (`core/fast_path_router.py`)**: Instantly handles common commands (app open/close, file searches, YouTube/web searches, media keys) without waiting on an LLM.
  - **Session Memory & Context (`core/memory.py`)**: SQLite-backed history & preferences with deterministic follow-up resolution (*"close it"*, *"open that folder"*).
  - **Local LLM Fallback (`core/llm_engine.py`)**: Uses Ollama (`llama3.2:3b`) with strict Pydantic schema validation (`LumiIntent`) for natural-language commands and offline Q&A (`general_answer`).
  - **Auto-Start Ollama**: Automatically launches Ollama in the background on startup if it isn't already running.
- **Smart Browser & Media Control**:
  - Reuses your existing Chrome window/tab (`actions/browser_control.py`) instead of spawning duplicate windows.
  - Supports direct YouTube video playback/search (`actions/youtube_helper.py`), Google web searches, and Windows media keys (`play_pause`, `next_track`, `prev_track`, `volume_up`, `volume_down`, `mute`).
- **System Tray & Floating Status Overlay**:
  - **Floating Status Pill (`ui/status_overlay.py`)**: Always-on-top indicator showing LUMI's live state (`Ready`, `Listening`, `Thinking`, `Executing`, `Paused`, etc.) with Pause/Resume and Exit buttons.
  - **System Tray Icon (`ui/tray_icon.py`)**: Minimal tray icon synchronized with the overlay to toggle listening or exit cleanly.
- **SACL Security Sandbox (`security/sacl.py`)**:
  - Every action—whether from the fast-path or the LLM—must pass a deterministic Python security layer before execution, with full audit logging to `logs/lumi_audit.log`.

---

## How It Works

```mermaid
flowchart LR
    A["Wake Word ('Alexa')"] --> B["VAD Speech Capture"]
    B --> C["Faster-Whisper STT"]
    C --> D{"Fast-Path Match?"}
    D -- Yes --> F["SACL Security Firewall"]
    D -- No --> E["Ollama (llama3.2:3b) + Pydantic"]
    E --> F
    F -- Blocked --> G["Reject & Audit Log"]
    F -- Needs Confirmation --> H["Voice Yes/No Prompt"]
    H -- Yes --> I["OS / Browser / Media Executor"]
    F -- Authorized --> I
    I --> J["TTS Spoken Response"]
```

### Pipeline States
1. `IDLE` — Waiting for the wake word (`"Alexa"`).
2. `WAKE_DETECTED` / `LISTENING` — Recording your spoken command via VAD.
3. `TRANSCRIBING` — Converting audio to text with `faster-whisper`.
4. `THINKING` — Matching via `fast_path_router` or querying Ollama.
5. `VALIDATING` — Checking permissions in the SACL firewall.
6. `CONFIRMING` — Asking for spoken `"Yes"` / `"No"` confirmation on sensitive actions.
7. `EXECUTING` — Running the authorized action on Windows.
8. `SPEAKING` — Reading the result back to you.

---

## Supported Commands

| Category | Intent | Example Voice Commands |
| :--- | :--- | :--- |
| **App Control** | `open_app`, `close_app` | *"Open VS Code"*, *"Can you close Chrome?"*, *"Open File Explorer"* |
| **YouTube** | `search_youtube`, `open_url` | *"Play lofi beats on YouTube"*, *"Search yt arijit singh"*, *"Open YouTube"* |
| **Web Search** | `search_web`, `open_url` | *"Search Google for Python decorators"*, *"Open Google"* |
| **Media Keys** | `media_control` | *"Pause music"*, *"Next track"*, *"Volume up"*, *"Mute"* |
| **File Search & Open** | `search_file`, `open_file` | *"Find resume.pdf in Downloads"*, *"Open notes.txt in Desktop"* |
| **File & Folder Creation** | `create_file`, `create_folder` | *"Create test.py in ProjectFolder"* *(asks for voice confirmation)* |
| **Q&A & Writing** | `general_answer`, `write_text` | *"What is the capital of France?"*, *"Write a short leave note"* |
| **System Info** | `system_info` | *"What's the time?"*, *"Check battery"*, *"Check RAM usage"* |

---

## Security Model (SACL)

LUMI never executes raw LLM output directly. All intents are checked by the **System Access Control Layer (`security/sacl.py`)** using rules defined in `config/lumi_config.py`:

- **Whitelisted Apps Only**: Only explicitly configured executables (`chrome`, `vscode`, `word`, `explorer`, `notepad`, `calculator`, `taskmanager`) can be opened or closed.
- **Named Path Aliases (No Raw Paths)**: File operations are restricted to four safe aliases—`Desktop`, `Downloads`, `ProjectFolder` (`~/Projects`), and `Documents`—with `os.path.commonpath` traversal protection.
- **Allowed File Extensions**: Only safe text/code extensions (`.py`, `.txt`, `.html`, `.md`, `.json`, `.css`, `.js`) can be created. Executables/scripts (`.exe`, `.bat`, `.ps1`, `.dll`, `.lnk`) are blocked.
- **Voice Confirmation**: `create_file`, `create_folder`, and `ui_action` always require a spoken `"Yes"` before execution.
- **Hard-Blocked Intents**: Destructive actions (`delete_file`, `delete_folder`, `move_file`, `format_drive`, `run_shell`) are permanently blocked.
- **Audit Logging**: Every authorization decision and execution result is recorded in `logs/lumi_audit.log`.

---

## Project Structure

```text
LUMI/
├── actions/
│   ├── browser_control.py   # Reuses existing Chrome windows/tabs via Win32 API
│   ├── media_control.py     # Sends Windows virtual media key events
│   ├── os_executor.py       # ACTION_REGISTRY dispatcher (apps, files, web, media, system info, text)
│   ├── tts_engine.py        # Hybrid Piper + pyttsx3 offline TTS with speech queue
│   └── youtube_helper.py    # Direct YouTube video / search URL builder
├── audio/
│   ├── stt_engine.py        # Faster-Whisper CPU int8 transcription
│   ├── vad_capture.py       # Energy-based voice activity detection
│   └── wake_word_listener.py# OpenWakeWord listener ("alexa")
├── config/
│   └── lumi_config.py       # Whitelists, path aliases, file limits, blocked intents
├── core/
│   ├── fast_path_router.py  # Deterministic regex/rule pre-LLM router
│   ├── llm_engine.py        # Ollama client with Pydantic retry/validation
│   ├── lumi_schema.py       # IntentType enum & LumiIntent Pydantic model
│   ├── memory.py            # SQLite SessionMemory & follow-up resolver
│   └── system_prompt.py     # System prompt for local LLM intent extraction
├── pipeline/
│   └── lumi_pipeline.py     # End-to-end voice state machine
├── security/
│   ├── audit_log.py         # JSONL/structured audit logger
│   └── sacl.py              # Security firewall & bounded file search
├── ui/
│   ├── status_overlay.py    # Always-on-top Tkinter status pill
│   └── tray_icon.py         # System tray icon (pystray)
├── scripts/
│   ├── run_lumi.py          # Main entry point (pipeline + overlay + tray)
│   ├── lumi_core_demo.py    # Text-only interactive demo (no mic required)
│   └── bench_llm.py         # LLM latency benchmark script
└── tests/
    ├── test_fast_path_router.py
    ├── test_memory.py
    ├── test_sacl.py
    ├── test_schema.py
    └── test_tts_engine.py
```

---

## Prerequisites & Setup

### 1. System Requirements
- **OS**: Windows 10 / 11
- **Python**: 3.12+
- **Ollama**: Installed locally with the `llama3.2:3b` model pulled:
  ```powershell
  ollama pull llama3.2:3b
  ```

### 2. Install Python Dependencies
Create and activate a virtual environment, then install the required packages:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install faster-whisper openwakeword sounddevice numpy pydantic requests pyttsx3 psutil pystray pillow pywin32 uiautomation pytest
```

---

## Running LUMI

### Full Voice Assistant (with Overlay & System Tray)
```powershell
python scripts/run_lumi.py
```
- Say **"Alexa"** to wake LUMI, then speak your command.
- Use the **floating status pill** (top-right) or **system tray icon** (bottom-right) to Pause/Resume listening or Exit.

### Text-Only Demo (No Microphone Required)
```powershell
python scripts/lumi_core_demo.py
```

### Run Unit Tests
```powershell
pytest
```
