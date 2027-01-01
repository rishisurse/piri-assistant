import importlib.util
import json
import subprocess
from pathlib import Path

from core.paths import APP_DIR as ROOT

SKILLS_DIR = ROOT / "skills"
REGISTRY_FILE = SKILLS_DIR / "registry.json"


def _load_registry() -> dict:
    if REGISTRY_FILE.exists():
        return json.loads(REGISTRY_FILE.read_text(encoding="utf-8"))
    return {}


def _save_registry(reg: dict) -> None:
    REGISTRY_FILE.write_text(json.dumps(reg, indent=2), encoding="utf-8")


def install_skill(repo_url: str, confirm_fn=None) -> str:
    name = repo_url.rstrip("/").split("/")[-1].removesuffix(".git")
    dest = SKILLS_DIR / name
    if dest.exists():
        subprocess.run(["git", "-C", str(dest), "pull"], check=True)
    else:
        subprocess.run(["git", "clone", "--depth", "1", repo_url, str(dest)], check=True)

    manifest_path = dest / "skill.json"
    if not manifest_path.exists():
        return f"Installed repo into {dest}, but no skill.json manifest was found."

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entry_file = dest / manifest.get("entry", "skill.py")
    preview = entry_file.read_text(encoding="utf-8", errors="ignore")[:700]

    prompt = (
        f"Enable external skill '{manifest.get('name', name)}'?\n\n"
        f"{manifest.get('description', '')}\n\n{preview}"
    )
    approved = confirm_fn(prompt) if confirm_fn else (input(f"\n{prompt}\nEnable? [y/N]: ").strip().lower() == "y")
    if not approved:
        return "Skill cloned, but NOT enabled."

    reg = _load_registry()
    reg[name] = {"path": str(dest), "enabled": True, "manifest": manifest}
    _save_registry(reg)
    return f"Skill '{name}' installed and enabled."


def load_enabled_skills() -> dict:
    """Return {func_name: callable} for all enabled skills."""
    loaded = {}
    for name, info in _load_registry().items():
        if not info.get("enabled"):
            continue
        manifest = info["manifest"]
        entry = Path(info["path"]) / manifest.get("entry", "skill.py")
        if not entry.exists():
            continue
        spec = importlib.util.spec_from_file_location(f"piri_skill_{name}", entry)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for fn_name in manifest.get("functions", []):
            if hasattr(mod, fn_name):
                loaded[fn_name] = getattr(mod, fn_name)
    return loaded


def list_skills() -> str:
    reg = _load_registry()
    if not reg:
        return "No external skills installed yet."
    return "\n".join(f"- {k} (enabled={v['enabled']}): {v['manifest'].get('description', '')}" for k, v in reg.items())