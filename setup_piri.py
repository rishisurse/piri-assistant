import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "piri_config.json"


def detect_nvidia_vram_gb() -> float:
    if not shutil.which("nvidia-smi"):
        return 0.0
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            text=True,
            timeout=5,
        )
        mbs = [int(line.strip()) for line in out.strip().splitlines() if line.strip().isdigit()]
        return round(max(mbs) / 1024, 1) if mbs else 0.0
    except Exception:
        return 0.0


def recommend_models(ram_gb: float, vram_gb: float) -> dict:
    # Choose local Ollama models based on available VRAM or system RAM
    if vram_gb >= 16 or (vram_gb == 0 and ram_gb >= 32):
        tier = "high"
        chat_model = "qwen3:14b"
        coder_model = "qwen2.5-coder:14b"
    elif vram_gb >= 6 or ram_gb >= 16:
        tier = "medium"
        chat_model = "qwen3:8b"
        coder_model = "qwen2.5-coder:7b"
    else:
        tier = "light"
        chat_model = "llama3.2:3b"
        coder_model = "qwen2.5-coder:3b"

    return {
        "tier": tier,
        "chat_model": chat_model,
        "coder_model": coder_model,
        "embed_model": "nomic-embed-text",
    }


def main():
    ram_gb = round(psutil.virtual_memory().total / (1024 ** 3), 1)
    cpu_cores = os.cpu_count() or 4
    vram_gb = detect_nvidia_vram_gb()
    models = recommend_models(ram_gb, vram_gb)

    print("=== Piri Local Hardware Detection ===")
    print(f"OS:          {platform.system()} {platform.release()}")
    print(f"CPU Cores:   {cpu_cores}")
    print(f"System RAM:  {ram_gb} GB")
    print(f"NVIDIA VRAM: {vram_gb} GB" if vram_gb else "NVIDIA VRAM: None detected (CPU/iGPU mode)")
    print(f"Tier:        {models['tier'].upper()}")
    print(f"Chat Model:  {models['chat_model']}")
    print(f"Code Model:  {models['coder_model']}")
    print(f"Embed Model: {models['embed_model']}")

    for folder in ("docs", "workspace", "skills", ".chroma_db"):
        (ROOT / folder).mkdir(exist_ok=True)

    memory_file = ROOT / "memory.txt"
    if not memory_file.exists():
        memory_file.write_text("", encoding="utf-8")

    config = {
        "hardware": {"ram_gb": ram_gb, "vram_gb": vram_gb, "cpu_cores": cpu_cores},
        "models": models,
        "tts": {"speak_by_default": True, "kokoro_model": "kokoro-v1.0.onnx", "kokoro_voices": "voices-v1.0.bin"},
        "paths": {"docs": "docs", "workspace": "workspace", "memory": "memory.txt"},
    }
    CONFIG_PATH.write_text(json.dumps(config, indent=2), encoding="utf-8")
    print(f"\nSaved configuration to {CONFIG_PATH}")

    if not shutil.which("ollama"):
        print("\n[!] Ollama CLI not found. Install Ollama from https://ollama.com and re-run this script.")
        sys.exit(0)

    pull = input("\nPull recommended Ollama models now? [Y/n]: ").strip().lower()
    if pull in ("", "y", "yes"):
        unique_models = list(dict.fromkeys([models["chat_model"], models["coder_model"], models["embed_model"]]))
        for m in unique_models:
            print(f"\nPulling {m}...")
            subprocess.run(["ollama", "pull", m], check=False)

    print("\nSetup complete! Run `python main.py` to start Piri.")


if __name__ == "__main__":
    main()