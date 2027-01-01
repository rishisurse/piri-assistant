import ctypes
import queue
import re
import socket
import threading
import time
from core.paths import APP_DIR as ROOT

_KOKORO = None
_KOKORO_LOCK = threading.Lock()
_STOP_AUDIO = threading.Event()


def stop_speaking() -> None:
    _STOP_AUDIO.set()
    try:
        import sounddevice as sd
        sd.stop()
    except Exception:
        pass


def _is_online() -> bool:
    try:
        with socket.create_connection(("speech.platform.bing.com", 443), timeout=0.8):
            return True
    except OSError:
        return False


def _get_kokoro():
    global _KOKORO
    with _KOKORO_LOCK:
        if _KOKORO is not None:
            return _KOKORO
        from kokoro_onnx import Kokoro

        voices_p = ROOT / "voices-v1.0.bin"
        for name in ("kokoro-v1.0.fp16.onnx", "kokoro-v1.0.onnx"):
            model_p = ROOT / name
            if model_p.exists() and voices_p.exists():
                _KOKORO = Kokoro(str(model_p), str(voices_p))
                return _KOKORO
        return None


def warmup_tts(config: dict | None = None) -> None:
    try:
        if not _is_online():
            kokoro = _get_kokoro()
            if kokoro is not None:
                voice = (config or {}).get("tts", {}).get("voice", "af_heart")
                lang = "en-gb" if voice.startswith("b") else "en-us"
                kokoro.create("Ready.", voice=voice, speed=1.0, lang=lang)
    except Exception:
        pass


def _clean_for_tts(text: str) -> str:
    text = re.sub(r"[*`#_~]+", "", text)
    text = re.sub(r"[^\x20-\x7E\n]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _split_fast(clean: str) -> list[str]:
    # Split sentences, and split long first sentences at commas so voice starts quickly
    raw_sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", clean) if s.strip()]
    out = []
    for s in raw_sents:
        if len(s) > 90 and "," in s:
            out.extend([p.strip() for p in s.split(",") if p.strip()])
        else:
            out.append(s)
    return out


def _speak_edge(clean: str, edge_voice: str = "en-US-AnaNeural") -> bool:
    try:
        import edge_tts

        mp3 = ROOT / "speech_tmp.mp3"
        edge_tts.Communicate(clean, edge_voice).save_sync(str(mp3))
        if _STOP_AUDIO.is_set():
            return True

        mci = ctypes.windll.winmm.mciSendStringW
        mci("close piri_tts", None, 0, None)
        mci(f'open "{mp3}" type mpegvideo alias piri_tts', None, 0, None)
        mci("play piri_tts", None, 0, None)

        buf = ctypes.create_unicode_buffer(64)
        while not _STOP_AUDIO.is_set():
            mci("status piri_tts mode", buf, 64, None)
            if buf.value.lower() != "playing":
                break
            time.sleep(0.05)

        mci("stop piri_tts", None, 0, None)
        mci("close piri_tts", None, 0, None)
        return True
    except Exception:
        return False


def speak(text: str, config: dict | None = None) -> None:
    clean = _clean_for_tts(text)
    if not clean:
        return

    _STOP_AUDIO.clear()
    tts_cfg = (config or {}).get("tts", {})
    voice = tts_cfg.get("voice", "af_heart")

    # Fast zero-CPU voice when online (falls back to offline Kokoro if offline)
    if voice != "system" and not tts_cfg.get("prefer_kokoro", False) and _is_online():
        edge_voice = tts_cfg.get("edge_voice", "en-US-AnaNeural")
        if _speak_edge(clean, edge_voice):
            return

    speed = float(tts_cfg.get("speed", 1.0))
    pitch = float(tts_cfg.get("pitch", 1.0))
    sentences = _split_fast(clean)
    if not sentences:
        return

    if voice != "system":
        try:
            import sounddevice as sd

            kokoro = _get_kokoro()
            if kokoro is not None:
                lang = "en-gb" if voice.startswith("b") else "en-us"
                audio_q: queue.Queue = queue.Queue(maxsize=3)

                def producer():
                    try:
                        for sent in sentences:
                            if _STOP_AUDIO.is_set():
                                break
                            samples, rate = kokoro.create(sent, voice=voice, speed=speed, lang=lang)
                            audio_q.put((samples, int(rate * pitch)))
                    finally:
                        audio_q.put(None)

                threading.Thread(target=producer, daemon=True).start()

                while True:
                    item = audio_q.get()
                    if item is None or _STOP_AUDIO.is_set():
                        break
                    samples, play_rate = item
                    sd.play(samples, play_rate)
                    sd.wait()
                return
        except Exception as e:
            (ROOT / "tts_error.log").write_text(str(e), encoding="utf-8")

    try:
        import pyttsx3
        ctypes.windll.ole32.CoInitialize(0)
        engine = pyttsx3.init()
        engine.setProperty("rate", 180)
        for sent in sentences:
            if _STOP_AUDIO.is_set():
                break
            engine.say(sent)
            engine.runAndWait()
        engine.stop()
    except Exception as e:
        (ROOT / "tts_error.log").write_text(str(e), encoding="utf-8")