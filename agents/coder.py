import subprocess
from pathlib import Path
import ollama

from core.paths import APP_DIR as ROOT


def _safe_path(workspace: Path, rel_path: str) -> Path:
    target = (workspace / rel_path).resolve()
    if workspace.resolve() not in target.parents and target != workspace.resolve():
        raise ValueError("Access outside workspace is blocked.")
    return target


def run_code_agent(config: dict, task: str, confirm_fn=None) -> str:
    workspace = (ROOT / config["paths"]["workspace"]).resolve()
    workspace.mkdir(exist_ok=True)
    model = config["models"]["coder_model"]

    def list_files(subdir: str = ".") -> str:
        """List files inside the workspace directory."""
        base = _safe_path(workspace, subdir)
        return "\n".join(str(p.relative_to(workspace)) for p in base.rglob("*")) or "(empty)"

    def read_file(path: str) -> str:
        """Read a UTF-8 file inside the workspace."""
        target = _safe_path(workspace, path)
        return target.read_text(encoding="utf-8", errors="ignore")[:8000]

    def write_file(path: str, content: str) -> str:
        """Write content to a file inside the workspace (asks confirmation)."""
        target = _safe_path(workspace, path)
        prompt = f"Allow Piri to write to {target.relative_to(ROOT)}?"
        allowed = confirm_fn(prompt) if confirm_fn else (input(f"\n[{prompt} y/N]: ").strip().lower() == "y")
        if not allowed:
            return "Cancelled by user."
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"Wrote {len(content)} chars to {path}."

    def run_shell(command: str) -> str:
        """Run a shell command inside the workspace (asks confirmation)."""
        prompt = f"Allow Piri to run shell command?\n\n{command}"
        allowed = confirm_fn(prompt) if confirm_fn else (input(f"\n[{prompt} y/N]: ").strip().lower() == "y")
        if not allowed:
            return "Cancelled by user."
        proc = subprocess.run(command, shell=True, cwd=workspace, capture_output=True, text=True, timeout=30)
        return f"Exit {proc.returncode}\nSTDOUT:\n{proc.stdout[:4000]}\nSTDERR:\n{proc.stderr[:2000]}"

    tools = {"list_files": list_files, "read_file": read_file, "write_file": write_file, "run_shell": run_shell}
    messages = [
        {
            "role": "system",
            "content": f"You are Piri's Code Assistant. Working directory is {workspace}. "
                       "Use tools to inspect, write, and test code. Be concise.",
        },
        {"role": "user", "content": task},
    ]

    for _ in range(8):
        resp = ollama.chat(model=model, messages=messages, tools=list(tools.values()))
        messages.append(resp.message)

        if not resp.message.tool_calls:
            return resp.message.content

        for call in resp.message.tool_calls:
            fn = tools.get(call.function.name)
            args = call.function.arguments or {}
            try:
                result = fn(**args) if fn else f"Unknown tool: {call.function.name}"
            except Exception as e:
                result = f"Tool error: {e}"
            messages.append({"role": "tool", "content": str(result)})

    return "Stopped after max tool steps."