import json
from pathlib import Path
import ollama

from core.paths import APP_DIR as ROOT
CONFIG_PATH = ROOT / "piri_config.json"


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        raise FileNotFoundError("piri_config.json missing. Run `python setup_piri.py` first.")
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def get_memory(config: dict) -> str:
    mem_path = ROOT / config["paths"]["memory"]
    return mem_path.read_text(encoding="utf-8").strip() if mem_path.exists() else ""


def add_memory(config: dict, fact: str) -> str:
    mem_path = ROOT / config["paths"]["memory"]
    with mem_path.open("a", encoding="utf-8") as f:
        f.write(fact.strip() + "\n")
    return f"Saved to memory: {fact}"


def chat_text(model: str, system: str, prompt: str, stream: bool = True) -> str:
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": prompt},
    ]
    if not stream:
        resp = ollama.chat(model=model, messages=messages)
        return resp.message.content

    full = []
    for chunk in ollama.chat(model=model, messages=messages, stream=True):
        token = chunk.message.content
        print(token, end="", flush=True)
        full.append(token)
    print()
    return "".join(full)


def embed_texts(model: str, texts: list[str]) -> list[list[float]]:
    resp = ollama.embed(model=model, input=texts)
    return resp["embeddings"] if isinstance(resp, dict) else resp.embeddings