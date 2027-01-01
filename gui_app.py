import asyncio
import ctypes
import html
import io
import json
import math
import os
import random
import re
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime
from functools import wraps
from pathlib import Path
from urllib.parse import quote, quote_plus
from urllib.request import Request, urlopen

if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

ctypes.windll.user32.SetProcessDPIAware()

import numpy as np
import ollama
import psutil
import piri_features
from PIL import ImageGrab
from PySide6.QtCore import QObject, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction, QColor, QIcon, QKeySequence, QLinearGradient, QPainter,
    QPainterPath, QPen, QPixmap, QRadialGradient, QShortcut,
)
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout,
    QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu, QMessageBox,
    QPushButton, QScrollArea, QSlider, QStackedWidget, QSystemTrayIcon,
    QVBoxLayout, QWidget,
)

from agents.coder import run_code_agent
from agents.digest import run_morning_digest
from agents.research import ask_research, index_documents
from core.llm import add_memory, get_memory, load_config
from core.paths import APP_DIR
from core.tts import speak, stop_speaking, warmup_tts
from setup_piri import detect_nvidia_vram_gb, recommend_models
from skills.manager import install_skill, load_enabled_skills

APPS = {
    "chrome": "chrome",
    "notepad": "notepad",
    "calculator": "calc",
    "explorer": "explorer",
    "settings": "ms-settings:",
    "spotify": "spotify:",
    "youtube": "https://www.youtube.com",
    "github": "https://github.com",
    "whatsapp": "https://web.whatsapp.com",
}

SEARCH_URLS = {
    "youtube": "https://www.youtube.com/results?search_query=",
    "google": "https://www.google.com/search?q=",
}

KEYS = {
    "new_tab": [0x11, 0x54],
    "new_file": [0x11, 0x4E],
    "press_enter": [0x0D],
    "play_pause": [0xB3],
    "close_tab": [0x11, 0x57],
    "scroll_down": [0x22],
    "scroll_up": [0x21],
    "next_tab": [0x11, 0x09],
    "previous_tab": [0x11, 0x10, 0x09],
}

SENSITIVE = ("delete", "remove", "pay", "buy", "bank", "checkout", "transfer", "format", "shut", "uninstall", "submit", "send")
HISTORY_FILE = APP_DIR / "chat_history.json"


# --- Windows & Input Helpers ---
def _win_folder(csidl: int, fallback: str) -> Path:
    buf = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(0, csidl, 0, 0, buf) == 0 and buf.value:
        return Path(buf.value)
    return Path.home() / fallback


def _find_window(title_part: str):
    user32 = ctypes.windll.user32
    found = []
    EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def cb(hwnd, _lp):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n > 0:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if title_part.lower() in buf.value.lower() and "piri" not in buf.value.lower():
                    found.append(hwnd)
        return True

    user32.EnumWindows(EnumProc(cb), 0)
    return found[0] if found else None


def focus_window(title_part: str) -> bool:
    hwnd = _find_window(title_part)
    if not hwnd:
        return False
    ctypes.windll.user32.ShowWindow(hwnd, 9)
    ctypes.windll.user32.SetForegroundWindow(hwnd)
    time.sleep(0.25)
    return True


def close_window_gracefully(title_part: str) -> bool:
    hwnd = _find_window(title_part)
    if not hwnd:
        return False
    ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)
    return True


def _find_start_menu_app(name: str) -> Path | None:
    roots = [
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / r"Microsoft\Windows\Start Menu\Programs",
        Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs",
    ]
    key = name.lower().strip()
    for base in roots:
        if base.exists():
            for lnk in base.rglob("*.lnk"):
                if key in lnk.stem.lower():
                    return lnk
    return None


def _set_clipboard_text(text: str) -> None:
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p

    raw = (text.replace("\r\n", "\n").replace("\n", "\r\n") + "\0").encode("utf-16-le")
    hmem = kernel32.GlobalAlloc(0x0042, len(raw))
    ptr = kernel32.GlobalLock(hmem)
    ctypes.memmove(ptr, raw, len(raw))
    kernel32.GlobalUnlock(hmem)
    user32.OpenClipboard(0)
    user32.EmptyClipboard()
    user32.SetClipboardData(13, hmem)
    user32.CloseClipboard()


def _send_vk_combo(codes: list[int]):
    for c in codes:
        ctypes.windll.user32.keybd_event(c, 0, 0, 0)
    for c in reversed(codes):
        ctypes.windll.user32.keybd_event(c, 0, 2, 0)


def _type_vk_chars(text: str):
    for ch in text:
        if ch == "\n":
            _send_vk_combo([0x0D])
            continue
        res = ctypes.windll.user32.VkKeyScanW(ord(ch))
        if res == -1:
            continue
        vk, shift = res & 0xFF, (res >> 8) & 1
        if shift:
            ctypes.windll.user32.keybd_event(0x10, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
        if shift:
            ctypes.windll.user32.keybd_event(0x10, 0, 2, 0)
        time.sleep(0.025)


def set_windows_volume(percent: int) -> int:
    pct = max(0, min(100, int(percent)))
    for _ in range(50):
        ctypes.windll.user32.keybd_event(0xAE, 0, 0, 0)
        ctypes.windll.user32.keybd_event(0xAE, 0, 2, 0)
    for _ in range(round(pct / 2)):
        ctypes.windll.user32.keybd_event(0xAF, 0, 0, 0)
        ctypes.windll.user32.keybd_event(0xAF, 0, 2, 0)
    return pct


def ensure_config() -> dict:
    cfg_path = APP_DIR / "piri_config.json"
    if cfg_path.exists():
        return load_config()
    ram_gb = round(psutil.virtual_memory().total / (1024 ** 3), 1)
    vram_gb = detect_nvidia_vram_gb()
    models = recommend_models(ram_gb, vram_gb)
    for folder in ("docs", "workspace", "skills"):
        (APP_DIR / folder).mkdir(exist_ok=True)
    mem = APP_DIR / "memory.txt"
    if not mem.exists():
        mem.write_text("", encoding="utf-8")
    cfg = {
        "hardware": {"ram_gb": ram_gb, "vram_gb": vram_gb, "cpu_cores": os.cpu_count() or 4},
        "models": models,
        "tts": {
            "speak_by_default": True,
            "voice": "af_heart",
            "edge_voice": "en-US-AnaNeural",
            "speed": 1.0,
            "pitch": 1.0,
            "live_voice": "Kore",
        },
        "paths": {"docs": "docs", "workspace": "workspace", "memory": "memory.txt"},
    }
    cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return cfg


def get_gemini_key(cfg: dict) -> str:
    k = cfg.get("gemini_api_key", "").strip()
    if k:
        return k
    sys.path.insert(0, str(APP_DIR))
    try:
        import config as user_cfg
        return getattr(user_cfg, "API_KEY", "").strip()
    except ImportError:
        return ""


def is_online() -> bool:
    try:
        with socket.create_connection(("generativelanguage.googleapis.com", 443), timeout=1.2):
            return True
    except OSError:
        return False


def open_in_chrome(url: str):
    try:
        os.startfile("chrome", arguments=url)
    except OSError:
        webbrowser.open(url)


def _format_bubble_html(text: str) -> str:
    parts = re.split(r"```(?:\w+)?\n?(.*?)```", text, flags=re.S)
    out = []
    for i, part in enumerate(parts):
        if i % 2 == 1:
            code = html.escape(part.strip("\n"))
            out.append(
                f'<pre style="background:#050914; border:1px solid #1e3a5f; '
                f'border-radius:8px; padding:8px 10px; margin:6px 0; '
                f'font-family:Consolas,monospace; font-size:12px; white-space:pre-wrap;">{code}</pre>'
            )
        else:
            seg = html.escape(part)
            seg = re.sub(
                r"`([^`]+)`",
                r'<code style="background:#172554; padding:1px 5px; border-radius:4px; font-family:Consolas,monospace;">\1</code>',
                seg,
            )
            seg = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", seg)
            out.append(seg.replace("\n", "<br>"))
    return "".join(out)


def list_kokoro_voices() -> list[str]:
    voices_p = APP_DIR / "voices-v1.0.bin"
    for name in ("kokoro-v1.0.fp16.onnx", "kokoro-v1.0.onnx"):
        model_p = APP_DIR / name
        if model_p.exists() and voices_p.exists():
            try:
                from kokoro_onnx import Kokoro
                return Kokoro(str(model_p), str(voices_p)).get_voices() + ["system"]
            except Exception:
                pass
    return ["af_heart", "af_sky", "af_bella", "bf_lily", "system"]


# --- Qt Signals & Backend ---
class Bridge(QObject):
    ask = Signal(str, object)
    live_state = Signal(bool)
    hotkey = Signal()
    msg = Signal(str, str)
    stream_start = Signal()
    stream_token = Signal(str)
    stream_end = Signal()
    live_chunk = Signal(str, str)
    live_turn_done = Signal()
    status = Signal(str)
    caption = Signal(str)
    orb = Signal(str)
    active_state = Signal(bool)


class PiriCore:
    def __init__(self, bridge: Bridge):
        self.bridge = bridge
        self.config = ensure_config()
        self.history: list[dict] = self._load_history()
        self.pending_image = None
        self.pending_doc_note = None
        self.stop_event = threading.Event()
        self.busy = False
        self.live_active = False
        self.live_loop = None
        self.live_session = None
        self.speaker_buffer = bytearray()
        self.live_thread = None
        self.live_task = None
        self.mute_while_speaking = bool(self.config.get("mute_while_speaking", True))
        self.mic_muted = False
        self._last_spoke_at = 0.0
        self.drop_audio = False
        self.reply_open = False
        self.playing = False
        self.dry_count = 0
        self.user_turn = 0
        self.pending_confirm = None

    def _load_history(self) -> list[dict]:
        if HISTORY_FILE.exists():
            try:
                return json.loads(HISTORY_FILE.read_text(encoding="utf-8"))[-16:]
            except Exception:
                pass
        return []

    def remember_turn(self, role: str, text: str):
        if not text.strip():
            return
        self.history.append({"role": role, "content": text})
        if len(self.history) > 20:
            self.history = self.history[-20:]
        HISTORY_FILE.write_text(json.dumps(self.history[-16:], indent=2), encoding="utf-8")

    def resolve_engine(self, req: str) -> str:
        if req == "gemini":
            return "gemini"
        if req == "local":
            return "local"
        return "gemini" if (get_gemini_key(self.config) and is_online()) else "local"

    def _voice_confirmed(self, action_key: str) -> bool:
        if self.pending_confirm and self.pending_confirm[0] == action_key and self.pending_confirm[1] < self.user_turn <= self.pending_confirm[1] + 3:
            self.pending_confirm = None
            return True
        self.pending_confirm = (action_key, self.user_turn)
        return False

    def ask_user(self, message) -> bool:
        box = {"ok": False, "done": threading.Event()}
        self.bridge.ask.emit(str(message), box)
        box["done"].wait(timeout=120)
        return box["ok"]

    STYLE = (
        "\nSPEAKING STYLE: talk like a sharp film-style AI sidekick: calm, warm and quick-witted. "
        "Use short, natural spoken sentences and contractions, with a light joke now and then, "
        "never during errors or serious topics. Vary your openings and don't read out lists or symbols. "
        "Do what was asked; if unclear, ask one short question. "
        "Bring up saved memory naturally when it helps, and match the user's language and mood. "
        "For news, call get_news and tell the top three headlines in your own words.\n"
    )

    def system_prompt(self) -> str:
        memories = get_memory(self.config)
        return (
            "You are Piri, a warm, caring, expressive personal AI companion. Always address the user as 'Master'. "
            "Speak naturally with genuine feeling, gentle warmth, and lively personality (never stiff or robotic). "
            "Master speaks English with an Indian accent and may mix Hindi, Marathi, or Hinglish—interpret slight speech transcription quirks from context and reply naturally in the same language. "
            "MEMORY: Whenever Master shares a personal fact, preference, goal, or correction, automatically call save_memory(fact). "
            "HONESTY: NEVER say you opened, closed, clicked, typed, saved, or adjusted anything unless the tool returned success. "
            "SCREENSHOT RULE: take_screenshot saves silently—NEVER call open_file after take_screenshot unless Master explicitly asks to show or open it. "
            "SENSITIVE ACTIONS: Only ask Master verbally for confirmation on genuinely sensitive actions (payments, deleting files, submitting forms, banking).\n"
            f"Saved memory about Master:\n{memories}"
        )

    def build_tools(self, engine: str) -> list:
        def open_app(name: str) -> str:
            """Open any installed Windows app (spotify, calculator, notepad, chrome, vscode, etc.) or website."""
            low = name.lower().strip()
            if low.startswith(("http://", "https://")):
                open_in_chrome(name)
                return f"Opened {name} in Chrome."
            if low == "spotify":
                sp = Path(os.environ.get("APPDATA", "")) / r"Spotify\Spotify.exe"
                os.startfile(str(sp)) if sp.exists() else os.startfile("spotify:")
                time.sleep(1.3)
                focus_window("Spotify")
                return "Opened Spotify."
            target = APPS.get(low)
            if target:
                open_in_chrome(target) if target.startswith("https://") else os.startfile(target)
                time.sleep(0.9)
                focus_window(low)
                return f"Opened {name}."
            lnk = _find_start_menu_app(low)
            if lnk:
                os.startfile(str(lnk))
                time.sleep(1.0)
                focus_window(low)
                return f"Opened {lnk.stem}."
            return f"Failed: Could not find app '{name}'."

        def close_app(name: str) -> str:
            """Close an open Windows application or viewer (Photos, Calculator, Notepad, Chrome, Spotify)."""
            low = name.lower().strip()
            if not self._voice_confirmed("close_app:" + low):
                return "Not closed yet. Ask Master to confirm, then call again only after a yes."
            candidates = [name]
            if any(k in low for k in ("screenshot", "photo", "image", "picture", "viewer")):
                candidates = [".png", ".jpg", ".jpeg", "piri_shot", "Photos"]
            for c in candidates:
                if close_window_gracefully(c):
                    return f"Closed {name}."
            return f"Failed: No open window found matching '{name}'."

        def take_screenshot(name: str = "") -> str:
            """Save a screenshot silently to Master's Pictures folder. NEVER open it unless Master asks."""
            out_name = name.strip() or f"piri_shot_{datetime.now():%Y%m%d_%H%M%S}"
            if not out_name.lower().endswith(".png"):
                out_name += ".png"
            pics = _win_folder(0x0027, "Pictures")
            target_dir = pics / "Screenshots" if (pics / "Screenshots").exists() else pics
            target_dir.mkdir(parents=True, exist_ok=True)
            dest = target_dir / Path(out_name).name
            ImageGrab.grab().save(dest)
            self._last_file = str(dest)
            return f"Saved screenshot silently to {dest}"

        def open_file(path: str = "") -> str:
            """Open a file or the most recent screenshot on Master's screen when asked to show it."""
            target = path.strip() or getattr(self, "_last_file", "")
            if not target or not Path(target).exists():
                return "Failed: No recent file or valid path to show."
            safe = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf", ".txt", ".docx", ".pptx", ".xlsx", ".csv"}
            if Path(target).suffix.lower() not in safe:
                return "Failed: I only open pictures and documents, not programs or scripts."
            os.startfile(target)
            return f"Opened {target}."

        def find_file(filename: str, open_folder: bool = False) -> str:
            """Search Desktop, Downloads, and Documents for a file by name."""
            candidates = [
                _win_folder(0x0010, "Desktop"),
                _win_folder(0x0005, "Documents"),
                Path.home() / "Downloads",
            ]
            matches = []
            for base in dict.fromkeys(candidates):
                if base.exists():
                    for p in base.rglob(f"*{filename}*"):
                        matches.append(p)
                        if len(matches) >= 6:
                            break
                if len(matches) >= 6:
                    break
            if not matches:
                return f"No files matching '{filename}' found."
            if open_folder:
                os.startfile(str(matches[0].parent))
            return "Found:\n" + "\n".join(str(m) for m in matches)

        def search_spotify(query: str, autoplay: bool = False) -> str:
            """Search inside the Spotify desktop app. Set autoplay=True to click the top result."""
            sp = Path(os.environ.get("APPDATA", "")) / r"Spotify\Spotify.exe"
            if sp.exists():
                os.startfile(str(sp))
                time.sleep(0.8)
            os.startfile("spotify:search:" + quote(query))
            time.sleep(2.0)
            focus_window("Spotify")
            if autoplay:
                return click_on("top song or playlist result play button", window_name="Spotify")
            return f"Opened Spotify search for '{query}'."

        def set_volume(percent: int) -> str:
            """Set Windows master volume from 0 to 100."""
            pct = set_windows_volume(percent)
            return f"Set volume to ~{pct}%."

        def set_brightness(percent: int) -> str:
            """Set laptop screen brightness from 0 to 100."""
            pct = max(0, min(100, int(percent)))
            cmd = (
                f"(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods)"
                f" | Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=1; Brightness={pct}}}"
            )
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", cmd],
                capture_output=True, text=True, timeout=6,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode != 0:
                return f"Failed to change brightness: {proc.stderr.strip()}"
            return f"Set screen brightness to {pct}%."

        def media_control(action: str) -> str:
            """Control media: play_pause, next_track, previous_track, mute, volume_up, volume_down."""
            vk_map = {"play_pause": 0xB3, "next_track": 0xB0, "previous_track": 0xB1, "mute": 0xAD, "volume_up": 0xAF, "volume_down": 0xAE}
            code = vk_map.get(action.lower().strip())
            if not code:
                return f"Unknown action. Use: {', '.join(vk_map)}"
            ctypes.windll.user32.keybd_event(code, 0, 0, 0)
            ctypes.windll.user32.keybd_event(code, 0, 2, 0)
            return f"Executed media control: {action}."

        def get_system_info() -> str:
            """Get laptop battery percentage, CPU usage, RAM usage, and free disk space."""
            bat = psutil.sensors_battery()
            bat_str = f"{bat.percent}% ({'charging' if bat.power_plugged else 'on battery'})" if bat else "No battery"
            ram = psutil.virtual_memory()
            disk = psutil.disk_usage(str(APP_DIR))
            return f"Battery: {bat_str} | CPU: {psutil.cpu_percent(interval=0.2)}% | RAM: {ram.percent}% used | Disk free: {round(disk.free / (1024**3), 1)} GB"

        def get_news(topic: str = "") -> str:
            """Get the latest news headlines, optionally about a topic. Use for any news question."""
            from xml.etree import ElementTree
            base = "https://news.google.com/rss"
            url = f"{base}/search?q={quote_plus(topic)}+when:1d&" if topic.strip() else f"{base}?"
            req = Request(url + "hl=en-IN&gl=IN&ceid=IN:en", headers={"User-Agent": "Mozilla/5.0"})
            with urlopen(req, timeout=8) as page:
                items = ElementTree.fromstring(page.read()).findall("./channel/item")[:5]
            if not items:
                return "Failed: no headlines found."
            return "\n".join(f"- {i.findtext('title')} ({i.findtext('pubDate')})" for i in items)

        def set_timer(minutes: float, label: str = "Timer") -> str:
            """Set a countdown timer in minutes and alert Master when done."""
            def alarm():
                msg = f"Master, your timer '{label}' is up!"
                self.bridge.msg.emit("piri", msg)
                self.bridge.caption.emit(msg)
                if not self.live_active:
                    speak(msg, self.config)

            t = threading.Timer(max(1.0, float(minutes) * 60.0), alarm)
            t.daemon = True
            t.start()
            return f"Timer '{label}' set for {minutes} minute(s)."

        def window_control(action: str) -> str:
            """Control Windows desktop: show_desktop, switch_window, minimize_active, maximize_active, lock_pc."""
            act = action.lower().strip()
            if act == "show_desktop":
                _send_vk_combo([0x5B, 0x44])
                return "Toggled desktop."
            if act == "switch_window":
                _send_vk_combo([0x12, 0x09])
                return "Switched window."
            if act == "minimize_active":
                ctypes.windll.user32.ShowWindow(ctypes.windll.user32.GetForegroundWindow(), 6)
                return "Minimized active window."
            if act == "maximize_active":
                ctypes.windll.user32.ShowWindow(ctypes.windll.user32.GetForegroundWindow(), 3)
                return "Maximized active window."
            if act == "lock_pc":
                if not self._voice_confirmed("lock_pc"):
                    return "Needs verbal confirmation: ask Master if they want to lock the PC."
                ctypes.windll.user32.LockWorkStation()
                return "Locked PC."
            return "Use: show_desktop, switch_window, minimize_active, maximize_active, lock_pc."

        def search_web(site: str, query: str) -> str:
            """Search youtube or google in Chrome."""
            base = SEARCH_URLS.get(site.lower().strip())
            if not base:
                return "Supported sites: youtube, google."
            open_in_chrome(base + quote_plus(query))
            return f"Opened {site} search in Chrome for: {query}"

        def play_video(query: str) -> str:
            """Play top YouTube video for a NEW query. Do not use for 1st/2nd video already on screen."""
            req = Request(SEARCH_URLS["youtube"] + quote_plus(query), headers={"User-Agent": "Mozilla/5.0"})
            page = urlopen(req, timeout=8).read().decode("utf-8", "ignore")
            found = re.search(r'"videoId":"([\w-]{11})"', page)
            if found:
                open_in_chrome("https://www.youtube.com/watch?v=" + found.group(1))
                return f"Playing YouTube video for: {query}"
            return search_web("youtube", query)

        def press_keys(action: str) -> str:
            """Press keys: new_tab, new_file, press_enter, play_pause, close_tab, scroll_down, scroll_up, next_tab, previous_tab."""
            codes = KEYS.get(action)
            if not codes:
                return f"Unknown action. Allowed: {', '.join(KEYS)}"
            if action in ("press_enter", "close_tab") and not self._voice_confirmed(action):
                return "Needs verbal confirmation: ask Master out loud first."
            _send_vk_combo(codes)
            time.sleep(0.25)
            return f"Pressed {action}."

        def type_text(text: str, target_window: str = "") -> str:
            """Focus target_window and type text cleanly."""
            if "\n" in text and not self._voice_confirmed("type:" + text):
                return "Needs verbal confirmation: ask Master out loud before pasting multiline text."
            if target_window and not focus_window(target_window):
                return f"Failed: no window matching '{target_window}'."
            if target_window:
                hwnd = _find_window(target_window)
                if ctypes.windll.user32.GetForegroundWindow() != hwnd:
                    return f"Failed: '{target_window}' did not come to front."
            if text.isascii() and "\n" not in text and len(text) <= 25:
                _type_vk_chars(text)
            else:
                _set_clipboard_text(text)
                time.sleep(0.08)
                _send_vk_combo([0x11, 0x56])
            time.sleep(0.1)
            return f"Typed '{text[:40]}' into {target_window or 'active window'}."

        def click_on(target: str, window_name: str = "") -> str:
            """Focus window_name if provided, find target on screen, and click it."""
            if any(w in target.lower() for w in SENSITIVE) and not self._voice_confirmed(target.lower()):
                return "Needs verbal confirmation: ask Master out loud before clicking this sensitive target."
            if window_name:
                focus_window(window_name)
            img = ImageGrab.grab()
            w, h = img.size
            img.thumbnail((1280, 1280))
            prompt = f'Point to the centre of "{target}". Reply ONLY JSON {{"point": [y, x]}} scaled 0 to 1000. If not visible reply {{}}.'
            if engine == "gemini" and get_gemini_key(self.config):
                from google import genai
                client = genai.Client(api_key=get_gemini_key(self.config))
                r = client.models.generate_content(
                    model="gemini-3.5-flash-lite",
                    contents=[img, prompt],
                    config={"response_mime_type": "application/json", "thinking_config": {"thinking_level": "low"}},
                )
                raw = r.text
            else:
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                r = ollama.chat(model="moondream", messages=[{"role": "user", "content": prompt, "images": [buf.getvalue()]}])
                raw = r.message.content
            m = re.search(r"\{.*\}", raw, re.S)
            data = json.loads(m.group(0)) if m else {}
            if "point" not in data:
                return f"Failed: Could not find '{target}' on screen."
            y, x = data["point"]
            px, py = int(x * w / 1000), int(y * h / 1000)
            ctypes.windll.user32.SetCursorPos(px, py)
            ctypes.windll.user32.mouse_event(0x0002, 0, 0, 0, 0)
            ctypes.windll.user32.mouse_event(0x0004, 0, 0, 0, 0)
            return f"Clicked '{target}' at ({px}, {py})."

        def look_at_screen(question: str) -> str:
            """Take a screenshot and answer what is currently displayed on screen."""
            img = ImageGrab.grab()
            img.thumbnail((1280, 1280))
            if engine == "gemini" and get_gemini_key(self.config):
                from google import genai
                client = genai.Client(api_key=get_gemini_key(self.config))
                r = client.models.generate_content(
                    model="gemini-3.5-flash-lite",
                    contents=[img, question],
                    config={"thinking_config": {"thinking_level": "low"}},
                )
                return r.text
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            r = ollama.chat(model="moondream", messages=[{"role": "user", "content": question, "images": [buf.getvalue()]}])
            return r.message.content

        def save_memory(fact: str) -> str:
            """Save an important fact or preference about Master into memory.txt."""
            return add_memory(self.config, fact)

        def get_time() -> str:
            """Get local date, time, and timezone."""
            return f"{datetime.now().astimezone():%A, %d %B %Y, %I:%M %p, %Z}"

        def search_my_docs(question: str) -> str:
            """Search uploaded local documents in ./docs with citations."""
            return ask_research(self.config, question)

        tools = [
            open_app, close_app, open_file, take_screenshot, find_file,
            search_spotify, set_volume, set_brightness, media_control,
            get_system_info, get_news, set_timer, window_control, search_web,
            play_video, press_keys, type_text, click_on, look_at_screen,
            save_memory, get_time, search_my_docs,
        ]
        tools.extend(piri_features.build_tools(self, open_app, set_volume))
        tools.extend(load_enabled_skills().values())
        return [self._safe(fn) for fn in tools]

    def _safe(self, fn):
        @wraps(fn)
        def run(*args, **kwargs):
            try:
                result = fn(*args, **kwargs)
                piri_features.log_action(fn.__name__, kwargs or args, result if fn.__name__ != "recent_actions" else "shown")
                return result
            except Exception as e:
                self.bridge.msg.emit("system", f"{fn.__name__} failed: {e}")
                return f"Failed: {e}"
        return run

    def send_text(self, text: str, engine_req: str, speak_on: bool):
        self.user_turn += 1
        self.remember_turn("user", text)

        if self.live_active and self.live_session and self.live_loop:
            self.speaker_buffer.clear()
            self.playing = False
            self.reply_open = False
            self.drop_audio = False
            self.bridge.active_state.emit(True)
            asyncio.run_coroutine_threadsafe(
                self.live_session.send_realtime_input(text=text),
                self.live_loop,
            )
            return

        if self.busy:
            return

        self.busy = True
        self.stop_event.clear()
        self.bridge.active_state.emit(True)
        self.bridge.orb.emit("thinking")
        self.bridge.status.emit("Thinking, Master...")

        def worker():
            try:
                engine = self.resolve_engine(engine_req)
                low = text.lower()
                if any(w in low for w in ("write a python script in workspace", "run shell", "run command")):
                    reply = run_code_agent(self.config, text, confirm_fn=self.ask_user)
                    self.bridge.msg.emit("piri", reply)
                elif engine == "gemini":
                    reply = self._gemini_chat(text)
                    self.bridge.msg.emit("piri", reply)
                else:
                    reply = self._local_stream(text)

                self.remember_turn("assistant", reply)
                self.bridge.caption.emit(reply[:140])
                if speak_on and reply.strip() and not self.stop_event.is_set():
                    self.bridge.orb.emit("speaking")
                    self.bridge.status.emit("Speaking, Master...")
                    speak(reply, self.config)
            except Exception as e:
                self.bridge.msg.emit("system", f"Error: {e}")
            finally:
                self.busy = False
                self.bridge.active_state.emit(False)
                self.bridge.orb.emit("idle")
                self.bridge.status.emit("Ready, Master")

        threading.Thread(target=worker, daemon=True).start()

    def _gemini_chat(self, text: str) -> str:
        key = get_gemini_key(self.config)
        if not key:
            return "Master, please add your Gemini API key in Settings, or switch to Local mode."
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=key)
        contents = []
        for m in self.history[:-1]:
            role = "user" if m["role"] == "user" else "model"
            contents.append(types.Content(role=role, parts=[types.Part.from_text(text=m["content"])]))

        parts = []
        if self.pending_image is not None:
            buf = io.BytesIO()
            self.pending_image.save(buf, format="PNG")
            parts.append(types.Part.from_bytes(data=buf.getvalue(), mime_type="image/png"))
            self.pending_image = None
        prompt = f"{self.pending_doc_note}\n\n{text}" if self.pending_doc_note else text
        self.pending_doc_note = None
        parts.append(types.Part.from_text(text=prompt))
        contents.append(types.Content(role="user", parts=parts))

        resp = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=self.system_prompt() + self.STYLE,
                tools=self.build_tools("gemini"),
                thinking_config=types.ThinkingConfig(thinking_level="low"),
            ),
        )
        return resp.text or "Done, Master."

    def _local_stream(self, text: str) -> str:
        model = self.config["models"]["chat_model"]
        sys_msg = self.system_prompt()
        messages = [{"role": "system", "content": sys_msg}] + self.history[-10:]

        if "1b" not in model:
            tools = self.build_tools("local")
            tool_map = {fn.__name__: fn for fn in tools}
            try:
                resp = ollama.chat(model=model, messages=messages, tools=tools, keep_alive="15m", options={"num_ctx": 4096})
                if not resp.message.tool_calls:
                    reply = resp.message.content or ""
                    self.bridge.stream_start.emit()
                    self.bridge.stream_token.emit(reply)
                    self.bridge.stream_end.emit()
                    return reply
                messages.append(resp.message)
                for call in resp.message.tool_calls:
                    if self.stop_event.is_set():
                        break
                    fn = tool_map.get(call.function.name)
                    out = fn(**(call.function.arguments or {})) if fn else "Failed: tool not found."
                    messages.append({"role": "tool", "content": str(out)})
            except Exception as e:
                self.bridge.msg.emit("system", f"Offline tools error: {e}")
                messages[0]["content"] += "\nA tool error happened. Only claim what a tool result confirms."
        else:
            messages[0]["content"] += "\nCHAT-ONLY MODE: you have no PC or web tools. Never claim you did something."

        self.bridge.stream_start.emit()
        chunks = []
        for chunk in ollama.chat(model=model, messages=messages, stream=True, keep_alive="15m", options={"num_ctx": 4096}):
            if self.stop_event.is_set():
                break
            tok = chunk.message.content
            if tok:
                chunks.append(tok)
                self.bridge.stream_token.emit(tok)
        self.bridge.stream_end.emit()
        return "".join(chunks)

    # --- Real-Time Gemini Live Voice ---
    def start_live(self):
        if self.live_active:
            return
        key = get_gemini_key(self.config)
        if not key or not is_online():
            self.bridge.msg.emit("system", "Live Voice needs internet + Gemini API key in Settings, Master.")
            self.bridge.caption.emit("Add your Gemini API key in Settings to use Live Voice.")
            return
        if self.live_thread and self.live_thread.is_alive():
            return
        self.live_active = True

        def run():
            try:
                asyncio.run(self._live_runner(key))
            except asyncio.CancelledError:
                pass

        self.live_thread = threading.Thread(target=run, daemon=True)
        self.live_thread.start()
        self.bridge.live_state.emit(True)

    def stop_live(self):
        self.live_active = False
        self.speaker_buffer.clear()
        self.playing = False
        self.reply_open = False
        self.drop_audio = False
        if self.live_task and self.live_loop and not self.live_loop.is_closed():
            self.live_loop.call_soon_threadsafe(self.live_task.cancel)
        self.bridge.live_state.emit(False)
        self.bridge.active_state.emit(False)
        self.bridge.orb.emit("idle")
        self.bridge.status.emit("Ready, Master")

    async def _live_runner(self, key: str):
        import sounddevice as sd
        from google import genai
        from google.genai import types

        self.live_loop = asyncio.get_running_loop()
        self.live_task = asyncio.current_task()
        if not self.live_active:
            return

        client = genai.Client(api_key=key, http_options={"api_version": "v1beta"})
        tools_list = self.build_tools("gemini")
        tool_map = {fn.__name__: fn for fn in tools_list}
        voice_name = self.config.get("tts", {}).get("live_voice", "Kore")

        live_config = {
            "response_modalities": ["AUDIO"],
            "input_audio_transcription": {},
            "output_audio_transcription": {},
            "speech_config": {"voice_config": {"prebuilt_voice_config": {"voice_name": voice_name}}},
            "tools": tools_list,
            "system_instruction": self.system_prompt() + self.STYLE + "\nRecent chat, for context only:\n"
            + "\n".join(f"{m['role']}: {m['content'][:300]}" for m in self.history[-8:]),
        }

        mic_dev = self.config.get("mic_device")
        try:
            dev_info = sd.query_devices(mic_dev, "input")
        except Exception:
            mic_dev = None
            try:
                dev_info = sd.query_devices(None, "input")
            except Exception as e:
                self.bridge.msg.emit("system", f"No microphone found: {e}")
                self.live_active = False
                self.bridge.live_state.emit(False)
                return
        native_sr = int(dev_info.get("default_samplerate") or 48000)
        block_size = max(512, int(native_sr * 0.1))
        mic_q: asyncio.Queue = asyncio.Queue()

        # Audio callbacks stay lightweight (no numpy inside PortAudio callback)
        def record_audio(indata, frames, t, status):
            if self.live_active:
                self.live_loop.call_soon_threadsafe(mic_q.put_nowait, bytes(indata))

        def play_audio(outdata, frames, t, status):
            size = len(outdata)
            if not self.playing:
                if len(self.speaker_buffer) >= 9600 or (self.speaker_buffer and not self.reply_open):
                    self.playing = True
                else:
                    outdata[:] = bytes(size)
                    return
            if not self.speaker_buffer:
                self.playing = False
                if self.reply_open:
                    self.dry_count += 1
                outdata[:] = bytes(size)
                return
            chunk = bytes(self.speaker_buffer[:size])
            del self.speaker_buffer[:size]
            self._last_spoke_at = time.time()
            outdata[:] = chunk + bytes(size - len(chunk))

        self.bridge.orb.emit("listening")
        self.bridge.status.emit("Listening, Master...")

        try:
            async with client.aio.live.connect(model="gemini-3.8-live", config=live_config) as session:
                self.live_session = session

                async def send_mic():
                    while self.live_active:
                        raw_in = await mic_q.get()
                        arr = np.frombuffer(raw_in, dtype=np.int16).astype(np.float32)
                        if native_sr != 16000:
                            target_len = max(1, int(len(arr) * 16000 / native_sr))
                            arr16 = np.interp(np.linspace(0, len(arr) - 1, target_len), np.arange(len(arr)), arr)
                        else:
                            arr16 = arr

                        speaking_or_echo = len(self.speaker_buffer) > 0 or (time.time() - self._last_spoke_at) < 0.45
                        if self.mic_muted or (speaking_or_echo and self.mute_while_speaking):
                            out_bytes = b"\x00" * (len(arr16) * 2)
                        else:
                            peak = float(np.max(np.abs(arr16))) if len(arr16) else 0.0
                            if self.config.get("mic_boost", True) and 400.0 < peak < 10000.0:
                                arr16 = arr16 * min(2.5, 16000.0 / peak)
                            out_bytes = np.clip(arr16, -32767, 32767).astype(np.int16).tobytes()
                        await session.send_realtime_input(audio={"data": out_bytes, "mime_type": "audio/pcm;rate=16000"})

                async def receive():
                    you_buf, piri_buf = [], []
                    while self.live_active:
                        async for resp in session.receive():
                            if not self.live_active:
                                break
                            if resp.tool_call:
                                self.bridge.orb.emit("thinking")
                                self.bridge.status.emit("Working on it, Master...")
                                responses = []
                                for call in resp.tool_call.function_calls:
                                    fn = tool_map.get(call.name)
                                    res = await asyncio.to_thread(fn, **(call.args or {})) if fn else "Tool not found."
                                    responses.append(types.FunctionResponse(id=call.id, name=call.name, response={"result": res}))
                                await session.send_tool_response(function_responses=responses)

                            sc = resp.server_content
                            if sc and sc.interrupted:
                                self.speaker_buffer.clear()
                                self.playing = False
                                self.bridge.active_state.emit(False)
                                self.bridge.orb.emit("listening")
                                self.bridge.status.emit("Listening, Master...")
                            if sc and sc.input_transcription and sc.input_transcription.text:
                                if not you_buf:
                                    self.user_turn += 1
                                t = sc.input_transcription.text
                                you_buf.append(t)
                                self.bridge.live_chunk.emit("You", t)
                                self.bridge.caption.emit("You: " + "".join(you_buf)[-110:])
                            if sc and sc.output_transcription and sc.output_transcription.text:
                                t = sc.output_transcription.text
                                piri_buf.append(t)
                                self.bridge.live_chunk.emit("Piri", t)
                                self.bridge.caption.emit("".join(piri_buf)[-130:])
                            if sc and (sc.interrupted or sc.turn_complete):
                                self.drop_audio = False
                                self.reply_open = False
                                if self.dry_count > 3:
                                    self.dry_count = 0
                            if resp.data and not self.drop_audio:
                                if not self.speaker_buffer:
                                    self.bridge.active_state.emit(True)
                                    self.bridge.orb.emit("speaking")
                                    self.bridge.status.emit("Speaking, Master...")
                                self.reply_open = True
                                self.speaker_buffer.extend(resp.data)
                            if sc and sc.turn_complete:
                                self.bridge.live_turn_done.emit()
                                self.bridge.active_state.emit(False)
                                if you_buf:
                                    self.remember_turn("user", "".join(you_buf))
                                    you_buf.clear()
                                if piri_buf:
                                    self.remember_turn("assistant", "".join(piri_buf))
                                    piri_buf.clear()
                                self.bridge.orb.emit("listening")
                                self.bridge.status.emit("Listening, Master...")

                with sd.RawInputStream(device=mic_dev, samplerate=native_sr, channels=1, dtype="int16", blocksize=block_size, callback=record_audio), \
                     sd.RawOutputStream(samplerate=24000, channels=1, dtype="int16", blocksize=2400, callback=play_audio):
                    await asyncio.gather(send_mic(), receive())
        except Exception as e:
            self.bridge.msg.emit("system", f"Live Voice ended: {e}")
            self.bridge.caption.emit(f"Live Voice stopped: {e}")
        finally:
            self.live_session = None
            self.live_task = None
            self.live_active = False
            self.reply_open = self.playing = False
            self.speaker_buffer.clear()
            self.bridge.live_state.emit(False)
            self.bridge.active_state.emit(False)
            self.bridge.orb.emit("idle")
            self.bridge.status.emit("Ready, Master")

    def stop_all(self):
        self.stop_event.set()
        self.drop_audio = self.live_active
        self.reply_open = False
        self.playing = False
        self.speaker_buffer.clear()
        stop_speaking()
        self.busy = False
        self.bridge.active_state.emit(False)
        self.bridge.orb.emit("listening" if self.live_active else "idle")
        self.bridge.status.emit("Listening, Master..." if self.live_active else "Ready, Master")


# --- Luminous Multi-Ribbon Iridescent Orb (Low-CPU) ---
class IridescentOrbWidget(QWidget):
    def __init__(self, size: int = 230):
        super().__init__()
        self.setFixedHeight(size)
        self.state = "idle"
        self.phase = 0.0
        self.energy = 0.25
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(60)

    def set_state(self, state: str):
        self.state = state

    def _tick(self):
        target_e = {"idle": 0.25, "listening": 0.65, "thinking": 0.80, "speaking": 1.0}.get(self.state, 0.25)
        self.energy += (target_e - self.energy) * 0.12
        speed = {"idle": 0.03, "listening": 0.065, "thinking": 0.095, "speaking": 0.12}.get(self.state, 0.03)
        self.phase += speed
        self.update()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        base_r = min(self.width(), self.height()) * 0.34
        breathe = base_r + math.sin(self.phase * 1.3) * (3.0 + self.energy * 4.0)

        halo = QRadialGradient(cx, cy, breathe * 1.65)
        halo.setColorAt(0.0, QColor(56, 189, 248, int(45 + 45 * self.energy)))
        halo.setColorAt(0.55, QColor(139, 92, 246, int(22 + 25 * self.energy)))
        halo.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QPointF(cx, cy), breathe * 1.65, breathe * 1.65)

        sphere = QRadialGradient(cx - breathe * 0.25, cy - breathe * 0.25, breathe * 1.1)
        sphere.setColorAt(0.0, QColor(186, 230, 253, 45))
        sphere.setColorAt(0.65, QColor(15, 30, 58, 120))
        sphere.setColorAt(1.0, QColor(56, 189, 248, 85))
        p.setBrush(sphere)
        p.setPen(QPen(QColor(186, 230, 253, 70), 1.4))
        p.drawEllipse(QPointF(cx, cy), breathe, breathe)

        p.setCompositionMode(QPainter.CompositionMode_Screen)
        ribbons = [
            (QColor(45, 212, 191, 155), QColor(56, 189, 248, 110), 3, 0.0, 1.0),
            (QColor(56, 189, 248, 150), QColor(167, 139, 250, 120), 4, 1.4, -0.85),
            (QColor(251, 146, 60, 135), QColor(244, 114, 182, 105), 3, 2.7, 0.7),
            (QColor(167, 139, 250, 145), QColor(45, 212, 191, 95), 2, 4.1, -1.1),
        ]
        steps = 32
        for c1, c2, lobes, offset, dir_mul in ribbons:
            path = QPainterPath()
            amp = (0.09 + 0.08 * self.energy) * breathe
            for i in range(steps + 1):
                ang = (i / steps) * math.tau
                r = breathe * 0.84 + amp * math.sin(lobes * ang + self.phase * dir_mul + offset) \
                    + (amp * 0.5) * math.cos((lobes - 1) * ang - self.phase * 0.8 + offset)
                pt = QPointF(cx + r * math.cos(ang), cy + r * math.sin(ang))
                if i == 0:
                    path.moveTo(pt)
                else:
                    path.lineTo(pt)
            path.closeSubpath()

            grad = QLinearGradient(cx - breathe, cy - breathe, cx + breathe, cy + breathe)
            grad.setColorAt(0.0, c1)
            grad.setColorAt(1.0, c2)
            p.setBrush(QColor(c1.red(), c1.green(), c1.blue(), 34))
            p.setPen(QPen(grad, 2.4))
            p.drawPath(path)


def create_tray_icon() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor("#0a101d"))
    p.setPen(QPen(QColor("#38bdf8"), 4))
    p.drawEllipse(6, 6, 52, 52)
    p.setBrush(QColor("#38bdf8"))
    p.setPen(Qt.NoPen)
    p.drawEllipse(20, 20, 24, 24)
    p.end()
    return QIcon(pm)


# --- Settings Dialog ---
VOICE_PROFILES = {
    "Ana — Cute & Fast (Online)":       {"live_voice": "Aoede", "edge_voice": "en-US-AnaNeural",  "voice": "af_sky",     "prefer_kokoro": False},
    "Neerja — Indian Warm (Online)":    {"live_voice": "Leda",  "edge_voice": "en-IN-NeerjaNeural","voice": "af_bella",   "prefer_kokoro": False},
    "Aria — Expressive (Online)":       {"live_voice": "Kore",  "edge_voice": "en-US-AriaNeural", "voice": "af_heart",   "prefer_kokoro": False},
    "Sonia — British Soft (Online)":    {"live_voice": "Aoede", "edge_voice": "en-GB-SoniaNeural","voice": "bf_lily",    "prefer_kokoro": False},
    "Jessica — Your Old Voice (Kokoro)": {"live_voice": "Aoede", "edge_voice": "en-US-AriaNeural", "voice": "af_jessica", "prefer_kokoro": True},
    "Sky — Cute Anime (Kokoro)":        {"live_voice": "Aoede", "edge_voice": "en-US-AnaNeural",  "voice": "af_sky",     "prefer_kokoro": True},
    "Heart — Warm Natural (Kokoro)":    {"live_voice": "Kore",  "edge_voice": "en-US-AriaNeural", "voice": "af_heart",   "prefer_kokoro": True},
}


class SettingsDialog(QDialog):
    def __init__(self, core: PiriCore, parent=None):
        super().__init__(parent)
        self.core = core
        self.setWindowTitle("Piri Settings")
        self.setFixedWidth(470)
        self.setStyleSheet("""
            QDialog { background:#0b1326; color:#e2e8f0; font-size:13px; }
            QComboBox, QLineEdit { background:#131f3a; color:#e2e8f0; border:1px solid #263d66; border-radius:7px; padding:6px 10px; }
            QPushButton { background:#182747; color:#e2e8f0; border:1px solid #263d66; border-radius:7px; padding:6px 12px; }
            QPushButton:hover { border-color:#38bdf8; }
        """)
        layout = QFormLayout(self)
        layout.setSpacing(10)

        self.engine_box = QComboBox()
        self.engine_box.addItems(["auto", "gemini", "local"])
        self.engine_box.setCurrentText(core.config.get("engine_pref", "auto"))

        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.Password)
        self.key_edit.setPlaceholderText("Paste Gemini API Key (leave blank to keep current)")

        # ONE clean unified Voice dropdown (7 best voices)
        voice_row = QHBoxLayout()
        self.voice_box = QComboBox()
        self.voice_box.addItems(list(VOICE_PROFILES.keys()))
        cur_prof = core.config.get("tts", {}).get("profile", "Ana — Cute & Fast (Online)")
        if self.voice_box.findText(cur_prof) >= 0:
            self.voice_box.setCurrentText(cur_prof)
        test_voice_btn = QPushButton("Test Voice")
        test_voice_btn.clicked.connect(self._test_voice)
        voice_row.addWidget(self.voice_box, 1)
        voice_row.addWidget(test_voice_btn)

        import sounddevice as sd
        mic_row = QHBoxLayout()
        self.mic_box = QComboBox()
        self.mic_box.addItem("System Default", None)
        for idx, dev in enumerate(sd.query_devices()):
            if dev["max_input_channels"] > 0:
                self.mic_box.addItem(f"{idx}: {dev['name'][:34]}", idx)
        pos = self.mic_box.findData(core.config.get("mic_device"))
        if pos >= 0:
            self.mic_box.setCurrentIndex(pos)
        test_mic_btn = QPushButton("Test Mic")
        test_mic_btn.clicked.connect(self._test_mic)
        mic_row.addWidget(self.mic_box, 1)
        mic_row.addWidget(test_mic_btn)

        self.speak_chk = QCheckBox("Speak text replies")
        self.speak_chk.setChecked(core.config.get("tts", {}).get("speak_by_default", True))

        self.mute_spk_chk = QCheckBox("Mute mic while Piri speaks (recommended on speakers)")
        self.mute_spk_chk.setChecked(core.mute_while_speaking)

        layout.addRow("Brain Engine:", self.engine_box)
        layout.addRow("Gemini API Key:", self.key_edit)
        layout.addRow("Piri Voice:", voice_row)
        layout.addRow("Microphone:", mic_row)
        layout.addRow("", self.speak_chk)
        layout.addRow("", self.mute_spk_chk)

        btn_row = QHBoxLayout()
        digest_btn = QPushButton("Morning Digest")
        digest_btn.clicked.connect(
            lambda: threading.Thread(
                target=lambda: core.bridge.msg.emit("piri", run_morning_digest(core.config, spoken=False)),
                daemon=True,
            ).start()
        )
        skill_btn = QPushButton("Add Skill (Git)")
        skill_btn.clicked.connect(self._add_skill)
        save_btn = QPushButton("Save")
        save_btn.setStyleSheet("background:#0284c7; border:none; color:white; font-weight:600;")
        save_btn.clicked.connect(self._save)
        btn_row.addWidget(digest_btn)
        btn_row.addWidget(skill_btn)
        btn_row.addWidget(save_btn)
        layout.addRow(btn_row)

    def _test_voice(self):
        prof = VOICE_PROFILES[self.voice_box.currentText()]
        test_cfg = {"tts": {**prof, "speed": 1.0, "pitch": 1.0}}
        threading.Thread(
            target=lambda: (stop_speaking(), speak("Hello Master! How does this voice sound to you?", test_cfg)),
            daemon=True,
        ).start()

    def _test_mic(self):
        dev = self.mic_box.currentData()

        def worker():
            import sounddevice as sd
            info = sd.query_devices(dev, "input")
            sr = int(info.get("default_samplerate") or 48000)
            self.core.bridge.caption.emit("Recording 2.5s mic test... Speak now!")
            rec = sd.rec(int(sr * 2.5), samplerate=sr, channels=1, dtype="int16", device=dev)
            sd.wait()
            self.core.bridge.caption.emit("Playing back what your mic heard...")
            sd.play(rec, sr)
            sd.wait()
            self.core.bridge.caption.emit("Mic test finished.")

        threading.Thread(target=worker, daemon=True).start()

    def _add_skill(self):
        url, ok = QInputDialog.getText(self, "Install Skill", "Enter Git repository URL:")
        if not ok or not url.strip():
            return
        repo = url.strip()
        self.core.bridge.msg.emit("system", f"Installing skill from {repo}...")

        def worker():
            try:
                res = install_skill(repo, confirm_fn=self.core.ask_user)
                self.core.bridge.msg.emit("system", res)
            except Exception as e:
                self.core.bridge.msg.emit("system", f"Skill install failed: {e}")

        threading.Thread(target=worker, daemon=True).start()

    def _save(self):
        prof_name = self.voice_box.currentText()
        prof = VOICE_PROFILES[prof_name]
        self.core.config["engine_pref"] = self.engine_box.currentText()
        tts = self.core.config.setdefault("tts", {})
        tts["profile"] = prof_name
        tts.update(prof)
        tts["speak_by_default"] = self.speak_chk.isChecked()
        self.core.mute_while_speaking = self.mute_spk_chk.isChecked()
        self.core.config["mute_while_speaking"] = self.core.mute_while_speaking
        self.core.config["mic_device"] = self.mic_box.currentData()
        if self.key_edit.text().strip():
            self.core.config["gemini_api_key"] = self.key_edit.text().strip()
        (APP_DIR / "piri_config.json").write_text(json.dumps(self.core.config, indent=2), encoding="utf-8")
        self.accept()


# --- Main Sleek Window ---
class PiriWindow(QWidget):
    def __init__(self, core: PiriCore, bridge: Bridge, quit_cb):
        super().__init__()
        self.core = core
        self.bridge = bridge
        self.quit_cb = quit_cb
        self.live_labels = {}
        self.stream_label = None
        self.drag_pos = None
        self.is_active = False

        self.setWindowTitle("Piri")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self.resize(860, 560)
        self.setStyleSheet("""
            QWidget#Root {
                background: qradialgradient(cx:0.5, cy:0.42, radius:0.8, stop:0 #14223b, stop:0.65 #0b1220, stop:1 #060a14);
                border: 1px solid #223452; border-radius: 16px; color: #e2e8f0;
            }
            QPushButton { background: transparent; color: #cbd5e1; border: none; border-radius: 8px; padding: 6px 10px; font-size: 13px; }
            QPushButton:hover { background: rgba(255,255,255,0.08); color: #ffffff; }
            QLineEdit { background: rgba(15,23,42,0.85); color: #e2e8f0; border: 1px solid #273c61; border-radius: 12px; padding: 10px 14px; font-size: 13px; }
            QLineEdit:focus { border-color: #38bdf8; }
            QScrollBar:vertical { width: 5px; background: transparent; }
            QScrollBar::handle:vertical { background: #263d66; border-radius: 2px; }
        """)
        self.setObjectName("Root")

        root_lay = QVBoxLayout(self)
        root_lay.setContentsMargins(18, 12, 18, 20)
        root_lay.setSpacing(6)

        title_bar = QHBoxLayout()
        title_lbl = QLabel("Piri")
        title_lbl.setStyleSheet("color:#e2e8f0; font-weight:600; font-size:13px;")
        self.dot_lbl = QLabel("● Ready")
        self.dot_lbl.setStyleSheet("color:#64748b; font-size:12px; margin-left:8px;")

        tray_btn = QPushButton("▼")
        tray_btn.setToolTip("Hide to System Tray")
        tray_btn.setFixedSize(30, 26)
        tray_btn.clicked.connect(self.hide)
        min_btn = QPushButton("—")
        min_btn.setFixedSize(30, 26)
        min_btn.clicked.connect(self.showMinimized)
        close_btn = QPushButton("✕")
        close_btn.setToolTip("Quit Piri completely")
        close_btn.setFixedSize(30, 26)
        close_btn.setStyleSheet("QPushButton:hover { background:#dc2626; color:white; }")
        close_btn.clicked.connect(self.quit_cb)

        title_bar.addWidget(title_lbl)
        title_bar.addWidget(self.dot_lbl)
        title_bar.addStretch()
        title_bar.addWidget(tray_btn)
        title_bar.addWidget(min_btn)
        title_bar.addWidget(close_btn)
        root_lay.addLayout(title_bar)

        self.pages = QStackedWidget()
        root_lay.addWidget(self.pages, 1)

        # Page 0: Voice Orb Stage
        voice_page = QWidget()
        v_lay = QVBoxLayout(voice_page)
        v_lay.addStretch(1)
        self.orb_widget = IridescentOrbWidget(235)
        v_lay.addWidget(self.orb_widget)

        self.stage_status = QLabel("Ready, Master")
        self.stage_status.setAlignment(Qt.AlignCenter)
        self.stage_status.setStyleSheet("color:#f8fafc; font-size:21px; font-weight:600; margin-top:4px;")
        v_lay.addWidget(self.stage_status)

        self.stage_hint = QLabel("Tap microphone or press Space to talk")
        self.stage_hint.setAlignment(Qt.AlignCenter)
        self.stage_hint.setWordWrap(True)
        self.stage_hint.setStyleSheet("color:#94a3b8; font-size:12px; margin-bottom:14px;")
        v_lay.addWidget(self.stage_hint)
        v_lay.addStretch(1)

        dock_row = QHBoxLayout()
        dock_row.addStretch()
        dock = QFrame()
        dock.setStyleSheet("""
            QFrame { background: rgba(30, 41, 59, 0.55); border: 1px solid rgba(148, 163, 184, 0.22); border-radius: 26px; }
            QPushButton { border-radius: 18px; padding: 6px; font-size: 16px; }
        """)
        dock_lay = QHBoxLayout(dock)
        dock_lay.setContentsMargins(16, 8, 16, 8)
        dock_lay.setSpacing(14)

        kbd_btn = QPushButton("⌨")
        kbd_btn.setToolTip("Open Chat View")
        kbd_btn.setFixedSize(36, 36)
        kbd_btn.clicked.connect(lambda: self.pages.setCurrentIndex(1))

        self.mic_hero_btn = QPushButton("🎤")
        self.mic_hero_btn.setToolTip("Start / Stop Live Voice (Space / Ctrl+Alt+P)")
        self.mic_hero_btn.setFixedSize(46, 46)
        self.mic_hero_btn.setStyleSheet("""
            QPushButton { background: qradialgradient(cx:0.5, cy:0.5, radius:0.6, stop:0 #f8fafc, stop:1 #94a3b8); color:#0f172a; border-radius:23px; font-size:18px; }
            QPushButton:hover { background: #ffffff; }
        """)
        self.mic_hero_btn.clicked.connect(self._toggle_live)

        self.mute_btn = QPushButton("🔇")
        self.mute_btn.setToolTip("Mute Microphone")
        self.mute_btn.setCheckable(True)
        self.mute_btn.setFixedSize(36, 36)
        self.mute_btn.setStyleSheet("QPushButton:checked { background: rgba(239,68,68,0.35); color:#fca5a5; }")
        self.mute_btn.toggled.connect(lambda on: setattr(self.core, "mic_muted", on))

        set_btn = QPushButton("⚙")
        set_btn.setToolTip("Settings")
        set_btn.setFixedSize(36, 36)
        set_btn.clicked.connect(lambda: SettingsDialog(self.core, self).exec())

        vol_btn = QPushButton("🔊")
        vol_btn.setToolTip("Volume")
        vol_btn.setFixedSize(34, 34)
        self.vol_slider = QSlider(Qt.Horizontal)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setValue(50)
        self.vol_slider.setFixedWidth(74)
        self.vol_slider.setVisible(False)
        self.vol_slider.setStyleSheet("""
            QSlider::groove:horizontal { height: 4px; background: rgba(148,163,184,0.3); border-radius: 2px; }
            QSlider::handle:horizontal { background: #e2e8f0; width: 12px; height: 12px; margin: -4px 0; border-radius: 6px; }
            QSlider::sub-page:horizontal { background: #cbd5e1; border-radius: 2px; }
        """)
        vol_btn.clicked.connect(lambda: self.vol_slider.setVisible(not self.vol_slider.isVisible()))
        self.vol_slider.sliderReleased.connect(
            lambda: threading.Thread(target=set_windows_volume, args=(self.vol_slider.value(),), daemon=True).start()
        )

        dock_lay.addWidget(kbd_btn)
        dock_lay.addSpacing(12)
        dock_lay.addWidget(self.mic_hero_btn)
        dock_lay.addWidget(self.mute_btn)
        dock_lay.addSpacing(8)
        dock_lay.addWidget(set_btn)
        dock_lay.addWidget(vol_btn)
        dock_lay.addWidget(self.vol_slider)
        dock_row.addWidget(dock)
        dock_row.addStretch()
        v_lay.addLayout(dock_row)
        self.pages.addWidget(voice_page)

        # Page 1: Chat View
        chat_page = QWidget()
        c_lay = QVBoxLayout(chat_page)
        c_lay.setContentsMargins(0, 6, 0, 0)

        chat_top = QHBoxLayout()
        orb_view_btn = QPushButton("◎ Voice View")
        orb_view_btn.clicked.connect(lambda: self.pages.setCurrentIndex(0))
        new_btn = QPushButton("New Chat")
        new_btn.clicked.connect(self._clear_chat)
        chat_set_btn = QPushButton("⚙ Settings")
        chat_set_btn.clicked.connect(lambda: SettingsDialog(self.core, self).exec())
        chat_top.addWidget(orb_view_btn)
        chat_top.addStretch()
        chat_top.addWidget(new_btn)
        chat_top.addWidget(chat_set_btn)
        c_lay.addLayout(chat_top)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setStyleSheet("background: transparent;")
        self.chat_container = QWidget()
        self.chat_lay = QVBoxLayout(self.chat_container)
        self.chat_lay.setSpacing(10)
        self.chat_lay.addStretch()
        self.scroll.setWidget(self.chat_container)
        c_lay.addWidget(self.scroll, 1)

        comp = QHBoxLayout()
        plus_btn = QPushButton("+")
        plus_btn.setFixedWidth(36)
        plus_btn.setStyleSheet("background:rgba(30,41,59,0.7); border:1px solid #273c61;")
        plus_btn.clicked.connect(self._upload_file)

        self.input = QLineEdit()
        self.input.setPlaceholderText("Ask Piri anything, Master...")
        self.input.returnPressed.connect(self._on_send_or_stop)

        self.chat_live_btn = QPushButton("🎤 Live")
        self.chat_live_btn.setStyleSheet("background:rgba(30,41,59,0.7); border:1px solid #273c61;")
        self.chat_live_btn.clicked.connect(self._toggle_live)

        self.action_btn = QPushButton("Send")
        self.action_btn.setFixedWidth(80)
        self.action_btn.setStyleSheet("background:#0284c7; color:white; font-weight:600;")
        self.action_btn.clicked.connect(self._on_send_or_stop)

        comp.addWidget(plus_btn)
        comp.addWidget(self.input, 1)
        comp.addWidget(self.chat_live_btn)
        comp.addWidget(self.action_btn)
        c_lay.addLayout(comp)
        self.pages.addWidget(chat_page)

        QShortcut(QKeySequence(Qt.Key_Space), voice_page).activated.connect(self._toggle_live)

        bridge.msg.connect(self._add_bubble)
        bridge.ask.connect(self._ask_dialog)
        bridge.live_state.connect(self._show_live_state)
        bridge.hotkey.connect(self._toggle_live)

        def announce(text):
            bridge.msg.emit("piri", text)
            bridge.caption.emit(text)
            if not self.core.live_active:
                speak(text, self.core.config)

        piri_features.start_background(announce, bridge.hotkey.emit)
        bridge.stream_start.connect(self._stream_start)
        bridge.stream_token.connect(self._stream_token)
        bridge.stream_end.connect(self._stream_end)
        bridge.live_chunk.connect(self._live_chunk)
        bridge.live_turn_done.connect(self._live_turn_done)
        bridge.status.connect(self.stage_status.setText)
        bridge.caption.connect(self.stage_hint.setText)
        bridge.orb.connect(self.orb_widget.set_state)
        bridge.active_state.connect(self._set_action_button)

        self._greet()

    def _ask_dialog(self, message: str, box: dict):
        self.showNormal()
        self.activateWindow()
        answer = QMessageBox.question(self, "Piri needs permission", message, QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        box["ok"] = answer == QMessageBox.Yes
        box["done"].set()

    def _set_action_button(self, active: bool):
        self.is_active = active
        if active:
            self.action_btn.setText("Stop")
            self.action_btn.setStyleSheet("background:#dc2626; color:white; font-weight:600;")
        else:
            self.action_btn.setText("Send")
            self.action_btn.setStyleSheet("background:#0284c7; color:white; font-weight:600;")

    def _on_send_or_stop(self):
        if self.is_active:
            self.core.stop_all()
            return
        text = self.input.text().strip()
        if not text:
            return
        self.input.clear()
        self._add_bubble("you", text)
        eng = self.core.config.get("engine_pref", "auto")
        spk = self.core.config.get("tts", {}).get("speak_by_default", True)
        self.core.send_text(text, eng, spk)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton and ev.position().y() < 50:
            self.drag_pos = ev.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, ev):
        if self.drag_pos is not None and ev.buttons() & Qt.LeftButton:
            self.move(ev.globalPosition().toPoint() - self.drag_pos)

    def mouseReleaseEvent(self, _ev):
        self.drag_pos = None

    def closeEvent(self, ev):
        ev.accept()
        self.quit_cb()

    def _greet(self):
        hr = datetime.now().hour
        part = "Good morning" if hr < 12 else ("Good afternoon" if hr < 17 else "Good evening")
        msg = random.choice([f"{part}, Master! Ready whenever you are.", f"Hey Master, {part.lower()}!"])
        self._add_bubble("piri", msg)

    def _add_bubble(self, role: str, text: str, rich: bool = True) -> QLabel:
        row = QHBoxLayout()
        lbl = QLabel()
        lbl.setWordWrap(True)
        lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lbl.setMaximumWidth(580)
        if rich and role in ("piri", "you"):
            lbl.setTextFormat(Qt.RichText)
            lbl.setText(_format_bubble_html(text))
        else:
            lbl.setTextFormat(Qt.PlainText)
            lbl.setText(text)

        if role == "you":
            lbl.setStyleSheet("background:#1d4ed8; color:white; padding:11px 15px; border-radius:14px; font-size:13px;")
            row.addStretch()
            row.addWidget(lbl)
        elif role == "system":
            lbl.setStyleSheet("color:#94a3b8; font-size:12px; padding:4px 10px;")
            row.addStretch()
            row.addWidget(lbl)
            row.addStretch()
        else:
            lbl.setStyleSheet("background:rgba(15,23,42,0.85); color:#e2e8f0; border:1px solid #223452; padding:11px 15px; border-radius:14px; font-size:13px;")
            row.addWidget(lbl)
            row.addStretch()

        self.chat_lay.insertLayout(self.chat_lay.count() - 1, row)
        QTimer.singleShot(20, lambda: self.scroll.verticalScrollBar().setValue(self.scroll.verticalScrollBar().maximum()))
        return lbl

    def _stream_start(self):
        self.stream_label = self._add_bubble("piri", "", rich=False)

    def _stream_token(self, tok: str):
        if self.stream_label:
            self.stream_label.setText(self.stream_label.text() + tok)
            self.scroll.verticalScrollBar().setValue(self.scroll.verticalScrollBar().maximum())

    def _stream_end(self):
        if self.stream_label:
            raw = self.stream_label.text()
            self.stream_label.setTextFormat(Qt.RichText)
            self.stream_label.setText(_format_bubble_html(raw))
        self.stream_label = None

    def _live_chunk(self, who: str, chunk: str):
        role = "you" if who == "You" else "piri"
        if who not in self.live_labels:
            self.live_labels[who] = self._add_bubble(role, "", rich=False)
        lbl = self.live_labels[who]
        lbl.setText(lbl.text() + chunk)
        self.scroll.verticalScrollBar().setValue(self.scroll.verticalScrollBar().maximum())

    def _live_turn_done(self):
        for lbl in self.live_labels.values():
            raw = lbl.text()
            lbl.setTextFormat(Qt.RichText)
            lbl.setText(_format_bubble_html(raw))
        self.live_labels.clear()

    def _toggle_live(self):
        if self.core.live_active:
            self.core.stop_live()
        else:
            self.core.start_live()

    def _show_live_state(self, on: bool):
        if on:
            self.dot_lbl.setText("● Live Voice")
            self.dot_lbl.setStyleSheet("color:#4ade80; font-size:12px; margin-left:8px;")
            self.stage_hint.setText("Tap microphone or press Space to pause")
            self.mic_hero_btn.setStyleSheet(
                "QPushButton { background: qradialgradient(cx:0.5, cy:0.5, radius:0.6, stop:0 #ffffff, stop:1 #38bdf8); "
                "color:#0f172a; border:2px solid #7dd3fc; border-radius:23px; font-size:18px; }"
            )
            self.chat_live_btn.setText("● Live ON")
            self.chat_live_btn.setStyleSheet("background:#059669; color:white; font-weight:600;")
        else:
            self.dot_lbl.setText("● Ready")
            self.dot_lbl.setStyleSheet("color:#64748b; font-size:12px; margin-left:8px;")
            self.stage_hint.setText("Tap microphone or press Space to talk")
            self.mic_hero_btn.setStyleSheet(
                "QPushButton { background: qradialgradient(cx:0.5, cy:0.5, radius:0.6, stop:0 #f8fafc, stop:1 #94a3b8); "
                "color:#0f172a; border-radius:23px; font-size:18px; }"
            )
            self.chat_live_btn.setText("🎤 Live")
            self.chat_live_btn.setStyleSheet("background:rgba(30,41,59,0.7); border:1px solid #273c61;")

    def _clear_chat(self):
        self.core.history.clear()
        HISTORY_FILE.write_text("[]", encoding="utf-8")
        while self.chat_lay.count() > 1:
            item = self.chat_lay.takeAt(0)
            if item.layout():
                while item.layout().count():
                    w = item.layout().takeAt(0).widget()
                    if w:
                        w.deleteLater()
        self._add_bubble("system", "New chat started, Master.", rich=False)

    def _upload_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Upload file or image", "", "Files (*.pdf *.txt *.md *.py *.java *.png *.jpg *.jpeg)")
        if not path:
            return
        p = Path(path)
        if p.suffix.lower() in (".png", ".jpg", ".jpeg"):
            from PIL import Image
            img = Image.open(p)
            img.thumbnail((1280, 1280))
            self.core.pending_image = img
            self._add_bubble("system", f"Attached image: {p.name}", rich=False)
            return

        docs_dir = APP_DIR / self.core.config["paths"]["docs"]
        docs_dir.mkdir(exist_ok=True)
        (docs_dir / p.name).write_bytes(p.read_bytes())
        self._add_bubble("system", f"Indexing '{p.name}' in background...", rich=False)
        self.core.bridge.status.emit("Indexing docs...")

        def idx_worker():
            try:
                chunks = index_documents(self.core.config)
                self.core.pending_doc_note = f"(Master attached '{p.name}' to docs.)"
                self.core.bridge.msg.emit("system", f"Uploaded & indexed '{p.name}' ({chunks} chunks).")
            except Exception as e:
                self.core.bridge.msg.emit("system", f"Indexing failed: {e}")
            finally:
                self.core.bridge.status.emit("Listening, Master..." if self.core.live_active else "Ready, Master")

        threading.Thread(target=idx_worker, daemon=True).start()


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(create_tray_icon())

    bridge = Bridge()
    core = PiriCore(bridge)
    threading.Thread(target=warmup_tts, args=(core.config,), daemon=True).start()

    tray = QSystemTrayIcon(create_tray_icon(), app)

    def quit_completely():
        core.stop_live()
        stop_speaking()
        tray.hide()
        app.quit()
        os._exit(0)

    win = PiriWindow(core, bridge, quit_completely)
    win.show()

    tray.setToolTip("Piri AI Assistant")
    menu = QMenu()
    act_open = QAction("Open Piri", app)
    act_open.triggered.connect(lambda: (win.showNormal(), win.activateWindow()))
    act_quit = QAction("Quit Piri", app)
    act_quit.triggered.connect(quit_completely)
    menu.addAction(act_open)
    menu.addAction(act_quit)
    tray.setContextMenu(menu)
    tray.activated.connect(lambda r: (win.showNormal(), win.activateWindow()) if r == QSystemTrayIcon.DoubleClick else None)
    tray.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()