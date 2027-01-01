# Piri – Personal AI Desktop Companion

**Piri** is a Windows desktop AI companion built with Python and PySide6. It combines real-time voice conversations, intelligent PC automation, screen awareness, and local-first privacy features in a modern, animated desktop interface.

Designed to work both online and offline, Piri supports Google Gemini and locally running Ollama models. The application can also be packaged as a standalone Windows executable (`Piri.exe`).

---

## ✨ Features

### 🧠 1. Hybrid AI Brain

Piri supports three AI operating modes: `Auto`, `Gemini`, and `Local`.

- **Online AI:** Powered by Google Gemini.
  - `gemini-3.8-live` for real-time voice conversations.
  - `gemini-3.5-flash-lite` for fast chat, tool execution, and vision.
- **Offline AI:** Automatically falls back to locally running Ollama models when internet connectivity is unavailable.
- **Privacy-focused:** Local models allow conversations and supported tasks to run directly on your computer.

### 🎙️ 2. Real-Time Voice & Expressive TTS

- Hands-free voice conversations using Gemini Live.
- Echo gating and interruption support.
- Multilingual understanding:
  - English
  - Hindi
  - Marathi
  - Hinglish
- Unified Piri Voice profiles supporting:
  - Online: `edge-tts`
  - Offline: `Kokoro ONNX` and `pyttsx3`
- Built-in microphone and voice testing tools in Settings.

### 🖥️ 3. Modern PySide6 Desktop Interface

- Animated multi-ribbon iridescent AI orb.
- Dedicated Voice Stage and Markdown Chat View.
- Collapsible volume controls.
- File and image uploads through the `+` button.
- Keyboard shortcuts:
  - `Space` – Toggle voice mode.
  - `Ctrl + Alt + P` – Global voice toggle.
- Windows System Tray integration.
- Custom desktop application icon.

### ⚙️ 4. Windows PC Control & Screen Awareness

Piri can interact with Windows and assist with everyday computer tasks.

**Application Control**
- Open and gracefully close applications such as Spotify, Calculator, Notepad, and Chrome.
- Launch applications through the Windows Start Menu.

**Screen Awareness & Interaction**
- `look_at_screen` – Understand the current screen.
- `click_on` – Interact with visible UI elements.
- `type_text` – Enter text.
- Keyboard and media controls.

**Hardware & System Controls**
- Adjust screen brightness.
- Control master volume.
- Monitor battery, CPU, and RAM usage.
- Create and manage timers.
- Find files on the computer.
- Capture screenshots silently.

### 🤖 5. Built-In AI Agents & Productivity Tools

Piri includes dedicated agents and productivity features.

**Local Document RAG – `agents/research.py`**

- Upload PDF, TXT, Markdown, and code files using the `+` button.
- Ask questions about uploaded documents.
- Retrieve relevant information using local embeddings.
- Provide file and page-level citations.
- Uses `nomic-embed-text` embeddings with NumPy.

**Code & Shell Agent – `agents/coder.py`**

- Create and manage files inside a designated workspace.
- Execute shell commands within the workspace.
- User confirmation before sensitive operations.

**Morning Digest – `agents/digest.py`**

- Optional Gmail integration.
- Google Calendar integration.
- Daily schedule and email briefing.

**Personal Companion – `piri_features.py`**

- Persistent memory using `memory.txt` and `chat_history.json`.
- Background reminders.
- Internship application tracker.
- Study and coding routines.
- Downloads folder organizer with undo support.
- Low-battery notifications.
- Action logging.

**Extensible Skills – `skills/manager.py`**

- Install custom Python skills from Git repositories.
- Uses `skill.json` and `skill.py` for skill definitions and implementation.
- Code preview before installation.
- User approval before loading external skills.

---

## 📁 Project Structure

```text
piri_local/
│
├── gui_app.py              # Main PySide6 interface, AI router,
│                           # Gemini Live integration and PC tools
│
├── piri_features.py        # Reminders, routines, internship
│                           # tracker, downloads organizer
│
├── main.py                 # Lightweight terminal CLI version
├── setup_piri.py           # Hardware detection and Ollama setup
├── voice_picker.py         # Interactive Kokoro voice audition
├── piri.ico                # Application and taskbar icon
├── requirements.txt        # Python dependencies
│
├── core/
│   ├── llm.py              # Ollama chat, embeddings and memory
│   ├── paths.py            # PyInstaller-safe path resolution
│   └── tts.py              # Hybrid online/offline TTS
│
├── agents/
│   ├── coder.py            # Workspace-scoped code and shell agent
│   ├── digest.py           # Gmail and Calendar morning digest
│   └── research.py         # Local document RAG and citations
│
└── skills/
    └── manager.py          # Dynamic Git skill installer and loader
```

---

## 🚀 Getting Started

### 1. Prerequisites

Make sure you have the following installed:

- Windows 10 or Windows 11.
- Python 3.12.
- [Ollama](https://ollama.com/) (optional, for offline AI and local embeddings).
- [Google AI Studio API Key](https://aistudio.google.com/) (optional, for Gemini chat, vision, and Live Voice).

### 2. Clone the Repository

```powershell
git clone https://github.com/rishisurse/piri-assistant.git

cd piri-assistant
```

### 3. Create a Virtual Environment

```powershell
py -3.12 -m venv .venv312
```

### 4. Install Dependencies

```powershell
.\.venv312\Scripts\python.exe -m pip install -r requirements.txt
```

### 5. Hardware Setup & Local Models (Optional)

Run the setup script to detect your hardware and configure local Ollama models.

```powershell
.\.venv312\Scripts\python.exe setup_piri.py
```

For offline Kokoro neural voices, place the following model files in the project root:

```text
kokoro-v1.0.fp16.onnx
voices-v1.0.bin
```

### 6. Run Piri

Launch the desktop application:

```powershell
.\.venv312\Scripts\python.exe gui_app.py
```

Once the application starts, open **Settings (⚙)** to:

- Add your Gemini API key.
- Select your microphone.
- Test available voices.
- Configure optional integrations and features.

---

## 📦 Building Piri.exe

Piri can be packaged into a Windows executable using PyInstaller.

Run the following command in PowerShell:

```powershell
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
```

After a successful build, the packaged application will be available inside the `dist_v2` directory.

---

## 🔒 Privacy & Security

Piri follows a local-first approach wherever possible.

The following sensitive files and directories are excluded from Git using `.gitignore`:

- API keys: `config.py`, `piri_config.json`
- OAuth credentials: `credentials.json`, `token.json`
- Personal memory: `memory.txt`, `chat_history.json`, `piri_data.json`
- Application logs.
- Local documents: `docs/`
- Personal workspace: `workspace/`

**Security measures:**

- Sensitive PC actions require explicit user confirmation.
- External Git-based skills require approval before execution.
- Shell commands start in the workspace folder but can affect other files, so Piri asks before running them.
- Local AI processing is available through Ollama.
- In online mode, voice, chats and screenshots are sent to Google.

---

## 🛠️ Technologies Used

| Category | Technologies |
|---|---|
| Language | Python 3.12 |
| Desktop UI | PySide6 |
| Online AI | Google Gemini |
| Local AI | Ollama |
| Voice | Gemini Live, edge-tts |
| Offline TTS | Kokoro ONNX, pyttsx3 |
| Embeddings | nomic-embed-text |
| Numerical Processing | NumPy |
| Packaging | PyInstaller |
| Platform | Windows 10/11 |

---

## 📌 Project Repository

**GitHub:** https://github.com/rishisurse/piri-assistant

---

*Piri is designed to be more than a chatbot. It aims to become a personal AI companion that can communicate, understand your screen, assist with coding, automate everyday PC tasks, and help manage your digital life.*


<img width="1115" height="707" alt="image" src="https://github.com/user-attachments/assets/01524545-88a7-4527-96ab-f33b90674596" />

<img width="1142" height="736" alt="image" src="https://github.com/user-attachments/assets/790e1dc6-54d4-47cd-a11c-793128afa050" />

