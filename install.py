"""Install the routing configuration locally. Never import credentials."""
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import tomllib

import tomlkit

ROOT = Path(__file__).resolve().parent
MODELS = {"main": "gpt-6.3-astra", "luna": "gpt-6-luna", "sol": "gpt-6.2-sol"}
SCRIPT = "scripts/detect-local-tools.sh"
COMMAND = 'bash "${CODEX_HOME:-$HOME/.codex}/scripts/detect-local-tools.sh"'


def preflight():
    version = subprocess.check_output(["codex", "--version"], text=True)
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", version)
    if not match or tuple(map(int, match.groups())) < (0, 177, 1):
        raise SystemExit("请先升级 Codex CLI 至 0.177.1 或更高版本")
    if not shutil.which("bwrap"):
        raise SystemExit("请安装 bubblewrap，例如 sudo apt install bubblewrap")
    subprocess.run(["codex", "login", "status"], check=True)
    catalog = json.loads(subprocess.check_output(["codex", "debug", "models"]))
    available = {m["slug"]: {level["effort"] for level in m["supported_reasoning_levels"]}
                 for m in catalog["models"] if m.get("visibility") != "hide"}
    for role, model in MODELS.items():
        required = {"medium", "low" if role == "luna" else "high"}
        if not required <= available.get(model, set()):
            raise SystemExit(f"{model} 或所需档位不可用，目录中有 " + ", ".join(available))


def read(path):
    return path.read_text(encoding="utf-8") if path.exists() else ""


def render(home):
    files = {"scripts/flash.py": (ROOT / "scripts/flash.py").read_text(), SCRIPT: (ROOT / SCRIPT).read_text()}
    for role, model in MODELS.items():
        name = "config.toml" if role == "main" else f"{role}.config.toml"
        doc = tomlkit.parse(read(home / name))
        hooks = doc.get("hooks")
        has_inline_hooks = hooks is not None and any(k != "state" for k in hooks)
        if has_inline_hooks or any(k in doc for k in ("profiles", "profile")):
            raise ValueError(f"请先迁移 {name} 中的 hooks 或旧 profile 设置")
        doc.update(model=model, model_reasoning_effort="medium")
        if role == "main":
            doc.update(sandbox_mode="workspace-write", approval_policy="on-request",
                       project_doc_max_bytes=32768)
            doc.setdefault("sandbox_workspace_write", {})["network_access"] = False
            doc.setdefault("agents", {}).update(max_concurrent_threads_per_session=3, max_depth=1)
        files[name] = tomlkit.dumps(doc)
    for path in (ROOT / "templates/agents").glob("*.toml"):
        files["agents/" + path.name] = path.read_text()

    hooks_path = home / "hooks.json"
    hooks = json.loads(read(hooks_path)) if hooks_path.exists() else {}
    groups = hooks.setdefault("hooks", {}).setdefault("SessionStart", [])
    for group in groups[:]:
        entries = group["hooks"]
        entries[:] = [e for e in entries if e.get("command") not in
                      (COMMAND, 'bash "$HOME/.codex/scripts/detect-local-tools.sh"')]
        if not entries:
            groups.remove(group)
    groups.append({"matcher": "^(startup|resume)$", "hooks": [
        {"type": "command", "command": COMMAND, "timeout": 8}]})
    files["hooks.json"] = json.dumps(hooks, ensure_ascii=False, indent=2) + "\n"

    rules = read(home / "AGENTS.md")
    block = (ROOT / "templates/routing.md").read_text().strip()
    start, end = block.splitlines()[0], block.splitlines()[-1]
    if start in rules or end in rules:
        if rules.count(start) != 1 or rules.count(end) != 1 or rules.index(start) > rules.index(end):
            raise ValueError("AGENTS.md 标记不完整")
        rules = rules.partition(start)[0] + block + rules.partition(end)[2]
    else:
        rules += ("\n\n" if rules else "") + block + "\n"
    if len(rules.encode()) > 32768:
        raise ValueError("合并后 AGENTS.md 超出 32 KiB")
    files["AGENTS.md"] = rules
    for name, content in files.items():
        if name.endswith(".toml"):
            tomllib.loads(content)
    return files


def strict_check(home):
    # EOF stops exec after config loading, before a model request.
    for profile in ([], ["-p", "luna"], ["-p", "sol"]):
        result = subprocess.run(["codex", "--strict-config", *profile, "exec"],
                                env=dict(os.environ, CODEX_HOME=str(home)),
                                input="", capture_output=True, text=True, timeout=20)
        if "No prompt provided via stdin." not in result.stderr:
            raise RuntimeError("Codex 配置校验失败 " + str(profile) + "\n" + "，请在本机检查配置")


def replace(path, data, mode):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    try:
        os.chmod(tmp.name, mode)
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def install(home):
    home = home.resolve()
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory = os.open(home, os.O_DIRECTORY | os.O_RDONLY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _install_locked(home)
    finally:
        os.close(directory)


def _install_locked(home):
    names = (SCRIPT, "scripts/flash.py", "agents/worker_sol.toml", "config.toml", "luna.config.toml", "sol.config.toml",
             "agents/worker_luna.toml", "agents/reviewer_luna.toml",
             "agents/reviewer_sol.toml", "hooks.json", "AGENTS.md")
    snapshot = {}
    for name in names:
        path = home / name
        if path.is_symlink() or path.parent.resolve() != path.parent:
            raise ValueError(f"请检查符号链接 {name}")
        snapshot[path] = ((path.read_bytes(), path.stat().st_mode & 0o777)
                          if path.exists() else None)
    files = render(home)
    changes = {}
    for name, body in files.items():
        path = home / name
        if path.is_symlink() or path.parent.resolve() != path.parent:
            raise ValueError(f"请检查符号链接 {name}")
        old = snapshot[path]
        current = (path.read_bytes(), path.stat().st_mode & 0o777) if path.exists() else None
        if current != old:
            raise RuntimeError(f"安装期间文件发生变化 {path.name}")
        new = (body.encode(), 0o700 if name == SCRIPT else 0o600)
        if old != new:
            changes[path] = old, new
    stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{time.time_ns()}"
    for path, (old, _) in changes.items():
        if old:
            with Path(f"{path}.bak.{stamp}").open("xb") as backup:
                os.fchmod(backup.fileno(), 0o600)
                backup.write(old[0])
    applied = []
    try:
        for path, (_, new) in changes.items():
            if path.is_symlink() or (path.read_bytes() if path.exists() else None) != (
                    changes[path][0][0] if changes[path][0] else None):
                raise RuntimeError(f"安装期间文件发生变化 {path.name}")
            replace(path, *new)
            applied.append(path)
        strict_check(home)
    except BaseException:
        for path in reversed(applied):
            old, new = changes[path]
            if path.is_symlink() or not path.exists() or path.read_bytes() != new[0]:
                continue  # Preserve independent edits made during validation.
            if old:
                replace(path, *old)
            else:
                path.unlink()
        raise
    print("已更新", len(applied), "个文件", *(str(p.relative_to(home)) for p in applied))


if __name__ == "__main__":
    os.umask(0o077)
    preflight()
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    install(home)
    subprocess.run(["bash", home / SCRIPT], input=b"{}", timeout=3, check=True)
    print("启动 Codex，运行 /hooks 审阅并信任 SessionStart。")
