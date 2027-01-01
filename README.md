# Piri — Personal AI Desktop Companion

**Piri** is a Windows desktop AI companion built with Python and `PySide6`. It combines real-time voice conversations, Windows PC automation, screen awareness, and local-first privacy tools inside a sleek animated desktop interface (packagable into a standalone `Piri.exe`).

---

## ✨ Key Features

- **Hybrid AI Brain (`Auto` / `Gemini` / `Local`)**
  - **Online:** Powered by **Google Gemini** (`gemini-3.8-live` for real-time voice and `gemini-3.5-flash-lite` for fast chat, tool use, and vision).
  - **Offline Fallback:** Automatically switches to **Ollama** local LLMs when offline so your assistant keeps working privately on your machine.
- **Real-Time Voice & Expressive TTS**
  - Hands-free **Gemini Live** voice conversations with echo gating, interruption support, and **Multilingual** understanding (English, Hindi, Marathi, Hinglish).
  - Unified **Piri Voice** profiles supporting fast online **`edge-tts`** and offline **`Kokoro ONNX`** / **`pyttsx3`** voices, plus built-in **Test Voice** and **Test Mic** tools in Settings.
- **Modern `PySide6` Desktop UI**
  - Animated multi-ribbon iridescent orb, Voice Stage + Markdown Chat View, collapsible volume control, `+` file/image upload, `Space` / `Ctrl + Alt + P` voice toggle, and Windows System Tray support.
- **Windows PC Control & Screen Awareness**
  - Open and gracefully close Windows apps (`Spotify`, `Calculator`, `Notepad`, `Chrome`, Start Menu apps).
  - Screen vision & UI interaction (`look_at_screen`, `click_on`, `type_text`, media/keyboard controls).
  - Laptop hardware controls: screen brightness, master volume, battery/CPU/RAM stats, timers, file finder, and silent screenshot capture.
- **Built-In Agents & Productivity (`agents/` & `piri_features.py`)**
  - **Local Document RAG (`agents/research.py`):** Upload PDFs, `.txt`, `.md`, or code via `+` and ask questions with exact file & page citations (using local `nomic-embed-text` embeddings + `numpy`).
  - **Code & Shell Agent (`agents/coder.py`):** Safe workspace-scoped file & shell execution with user confirmation prompts.
  - **Morning Digest (`agents/digest.py`):** Optional Gmail & Google Calendar daily briefing.
  - **Personal Companion (`piri_features.py`):** Persistent memory (`memory.txt` + `chat_history.json`), background reminders, internship application tracker, study/coding routines, Downloads organizer (with undo), low-battery alerts, and action logging.
  - **Extensible Skills (`skills/manager.py`):** Install custom Python skills from Git repositories (`skill.json` + `skill.py`) with code preview and approval.

---

## 📁 Project Structure

```text
piri_local/
├── gui_app.py          # PySide6 desktop UI, Gemini Live / Ollama router & PC tools
├── piri_features.py    # Reminders, internship tracker, routines, Downloads tidy-up, hotkey
├── main.py             # Lightweight terminal CLI version
├── setup_piri.py       # Hardware detection (RAM / VRAM) & local Ollama model setup
├── voice_picker.py     # Interactive Kokoro voice audition tool
├── piri.ico            # App & taskbar icon
├── requirements.txt    # Python dependencies
├── core/
│   ├── llm.py          # Ollama chat, embeddings & memory helpers
│   ├── paths.py        # Frozen-safe path resolution for PyInstaller
│   └── tts.py          # Hybrid TTS (edge-tts online + Kokoro / pyttsx3 offline)
├── agents/
│   ├── coder.py        # Workspace-sandboxed code & shell agent
│   ├── digest.py       # Optional Gmail + Calendar Morning Digest
│   └── research.py     # Local document indexer & RAG citation engine
└── skills/
    └── manager.py      # Dynamic Git skill installer & loader



🚀 Getting Started
1. Prerequisites
Windows 10/11 with Python 3.12
Ollama (optional, for offline LLMs & local document embeddings) from ollama.com
Google AI Studio API Key (optional, for Gemini chat, vision & Live Voice)
2. Installation
Powershell
py -3.12 -m venv .venv312
.\.venv312\Scripts\python.exe -m pip install -r requirements.txt
3. Hardware Setup & Local Models (Optional for Offline Mode)
Powershell
.\.venv312\Scripts\python.exe setup_piri.py
(If you want offline Kokoro neural voices, place kokoro-v1.0.fp16.onnx and voices-v1.0.bin in the project root.)
4. Run Piri
Powershell
.\.venv312\Scripts\python.exe gui_app.py
Click ⚙ Settings inside the app to paste your Gemini API key, select your microphone, test voices, or set up optional features.
📦 Building Piri.exe
Powershell
.\.venv312\Scripts\python.exe -m PyInstaller -y --noconsole --onedir --name Piri --distpath dist_v2 `
  --icon=piri.ico `
  --collect-all kokoro_onnx `
  --collect-all espeakng_loader `
  --collect-all phonemizer `
  --collect-all _sounddevice_data `
  --collect-all onnxruntime `
  --hidden-import=edge_tts `
  --hidden-import=pyttsx3.drivers `
  --hidden-import=pyttsx3.drivers.sapi5 `
  gui_app.py