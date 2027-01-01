import json
import sounddevice as sd
from kokoro_onnx import Kokoro
from core.paths import APP_DIR as ROOT

MODEL_PATH = next(
    (ROOT / n for n in ("kokoro-v1.0.fp16.onnx", "kokoro-v1.0.onnx") if (ROOT / n).exists()),
    None,
)
VOICES_PATH = ROOT / "voices-v1.0.bin"

if not MODEL_PATH or not VOICES_PATH.exists():
    raise FileNotFoundError("Missing kokoro-v1.0.fp16.onnx or voices-v1.0.bin in piri_local/")

kokoro = Kokoro(str(MODEL_PATH), str(VOICES_PATH))
voices = kokoro.get_voices()

CUTE_PICKS = ["af_heart", "af_sky", "af_bella", "af_nicole", "af_nova", "af_aoede", "bf_lily", "bf_emma", "jf_alpha", "jf_nezumi"]
SAMPLE = "Hey! I am Piri, your personal AI assistant. How does this voice sound?"


def play_voice(name: str, speed: float = 1.0, pitch: float = 1.0):
    lang = "en-gb" if name.startswith("b") else "en-us"
    samples, rate = kokoro.create(SAMPLE, voice=name, speed=speed, lang=lang)
    sd.play(samples, int(rate * pitch))
    sd.wait()


def save_choice(name: str, speed: float = 1.0, pitch: float = 1.0):
    cfg_path = ROOT / "piri_config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.exists() else {}
    cfg.setdefault("tts", {})
    cfg["tts"]["voice"] = name
    cfg["tts"]["speed"] = speed
    cfg["tts"]["pitch"] = pitch
    cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    print(f"Saved! Piri will now use '{name}' (speed={speed}, pitch={pitch}).")


print(f"\n=== All {len(voices)} Available Kokoro Voices ===")
print("Prefixes: af=US Female, bf=UK Female, jf=Japanese Female, hf=Hindi Female, zf=Chinese Female, am/bm=Male\n")
for i, v in enumerate(voices, start=1):
    tag = "  <-- popular" if v in CUTE_PICKS else ""
    print(f" {i:2d}. {v}{tag}")

print("\nCommands:")
print("  Type a number or name (e.g. '4' or 'af_heart') to hear it")
print("  Add speed & pitch to tweak (e.g. 'af_heart 1.0 1.06')")
print("  Type 'cute' to preview the top cute female voices in a row")
print("  Type 'save af_heart' (or 'save af_heart 1.0 1.06') to save your choice")
print("  Type 'q' to quit\n")

while True:
    cmd = input("Voice> ").strip()
    if not cmd or cmd.lower() in ("q", "quit", "exit"):
        break
    if cmd.lower() == "cute":
        for v in CUTE_PICKS:
            if v in voices:
                print(f"Playing {v}...")
                play_voice(v, 1.0, 1.0)
        continue

    parts = cmd.split()
    saving = parts[0].lower() == "save"
    if saving:
        parts = parts[1:]
    if not parts:
        continue

    pick = parts[0]
    if pick.isdigit() and 1 <= int(pick) <= len(voices):
        pick = voices[int(pick) - 1]
    if pick not in voices:
        print(f"Unknown voice '{pick}'.")
        continue

    speed = float(parts[1]) if len(parts) > 1 else 1.0
    pitch = float(parts[2]) if len(parts) > 2 else 1.0
    print(f"Playing {pick} (speed={speed}, pitch={pitch})...")
    play_voice(pick, speed, pitch)
    if saving:
        save_choice(pick, speed, pitch)