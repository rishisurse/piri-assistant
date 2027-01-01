"""Reminders, internship tracker, routines, Downloads tidy-up, action log, battery alert."""
import ctypes
import json
import os
import shutil
import threading
import time
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

import psutil

from core.paths import APP_DIR

DATA = APP_DIR / "piri_data.json"
LOG = APP_DIR / "actions.log"
DOWNLOADS = Path.home() / "Downloads"
LOCK = threading.Lock()
GROUPS = {"Images": ".png .jpg .jpeg .gif .webp", "Documents": ".pdf .docx .doc .pptx .xlsx .txt",
          "Archives": ".zip .rar .7z", "Media": ".mp3 .mp4 .mkv .wav", "Installers": ".exe .msi"}


def load() -> dict:
    base = {"reminders": [], "applications": {}, "undo": []}
    if DATA.exists():
        base.update(json.loads(DATA.read_text(encoding="utf-8")))
    return base


def save(data: dict):
    DATA.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def log_action(name, args, result):
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%d-%m %H:%M} {name} {args} -> {str(result)[:120]}\n")


def plan_moves():
    moves = []
    for p in DOWNLOADS.iterdir():
        for folder, types in GROUPS.items():
            if p.is_file() and p.suffix.lower() in types.split():
                dest = DOWNLOADS / folder / p.name
                if not dest.exists():  # never overwrite
                    moves.append((str(p), str(dest)))
    return moves


def build_tools(core, open_app, set_volume):
    def add_reminder(text: str, when: str) -> str:
        """Save a reminder. 'when' must be 'YYYY-MM-DD HH:MM' (24-hour). Call get_time first."""
        datetime.strptime(when, "%Y-%m-%d %H:%M")
        with LOCK:
            data = load()
            data["reminders"].append({"text": text, "when": when})
            save(data)
        return f"Reminder saved for {when}."

    def list_reminders() -> str:
        """List reminders that are still pending."""
        return "\n".join(f"{r['when']}: {r['text']}" for r in load()["reminders"]) or "No reminders."

    def track_application(company: str, status: str, note: str = "") -> str:
        """Add or update an internship application, e.g. status applied, interview, rejected, offer."""
        with LOCK:
            data = load()
            data["applications"][company] = {"status": status, "note": note,
                                             "updated": f"{datetime.now():%Y-%m-%d}"}
            save(data)
        return f"Saved {company}: {status}."

    def list_applications() -> str:
        """List tracked internship applications."""
        apps = load()["applications"]
        return "\n".join(f"{c}: {a['status']} ({a['updated']}) {a['note']}" for c, a in apps.items()) or "None yet."

    def start_routine(name: str) -> str:
        """Run a routine: 'study' or 'coding'."""
        if name.lower() == "study":
            os.startfile("https://leetcode.com")
            (APP_DIR / "docs").mkdir(exist_ok=True)
            os.startfile(APP_DIR / "docs")
            set_volume(25)
            when = datetime.fromtimestamp(time.time() + 45 * 60)
            add_reminder("45-minute study session is over, take a break.", f"{when:%Y-%m-%d %H:%M}")
            return "Study mode: opened LeetCode and docs, volume 25%, break reminder in 45 minutes."
        if name.lower() == "coding":
            results = [open_app("vscode"), open_app("https://github.com")]
            return " | ".join(results)
        return "Failed: I only know study and coding."

    def organise_downloads(apply: bool = False) -> str:
        """Sort Downloads into folders. Call with apply=False first and tell Master the plan."""
        moves = plan_moves()
        if not moves:
            return "Downloads is already tidy."
        if not apply or not core._voice_confirmed("organise_downloads"):
            names = ", ".join(Path(a).name for a, _ in moves[:8])
            return (f"Nothing moved yet. {len(moves)} files would move, e.g. {names}. "
                    "Ask Master; only after a yes call again with apply=True.")
        done = []
        for src, dest in moves:
            Path(dest).parent.mkdir(exist_ok=True)
            shutil.move(src, dest)
            done.append((src, dest))
        with LOCK:
            data = load()
            data["undo"] = done
            save(data)
        return f"Moved {len(done)} files. Say undo to put them back."

    def undo_organise() -> str:
        """Put back the files moved by the last organise_downloads."""
        with LOCK:
            data = load()
            count = 0
            for src, dest in data["undo"]:
                if Path(dest).exists() and not Path(src).exists():
                    shutil.move(dest, src)
                    count += 1
            data["undo"] = []
            save(data)
        return f"Restored {count} files."

    def recent_actions() -> str:
        """Show the last things Piri actually did."""
        return "\n".join(LOG.read_text(encoding="utf-8").splitlines()[-10:]) if LOG.exists() else "Nothing yet."

    return [add_reminder, list_reminders, track_application, list_applications,
            start_routine, organise_downloads, undo_organise, recent_actions]


def start_background(announce, on_hotkey):
    def watch():
        warned = False
        while True:
            try:
                with LOCK:
                    data = load()
                    now = f"{datetime.now():%Y-%m-%d %H:%M}"
                    due = [r for r in data["reminders"] if r["when"] <= now]
                    if due:
                        data["reminders"] = [r for r in data["reminders"] if r["when"] > now]
                        save(data)
                for r in due:
                    announce(f"Reminder: {r['text']}")
                bat = psutil.sensors_battery()
                low = bool(bat) and bat.percent <= 15 and not bat.power_plugged
                if low and not warned:
                    announce(f"Battery is at {bat.percent} percent. Please plug in.")
                warned = low
            except Exception as e:
                print("background:", e)
            time.sleep(20)

    def hotkey():  # Ctrl + Alt + P
        if ctypes.windll.user32.RegisterHotKey(None, 1, 0x0001 | 0x0002, 0x50):
            msg = wintypes.MSG()
            while ctypes.windll.user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == 0x0312:
                    on_hotkey()

    for job in (watch, hotkey):
        threading.Thread(target=job, daemon=True).start()