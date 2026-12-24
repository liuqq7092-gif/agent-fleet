#!/usr/bin/env python3
"""Agent Fleet — phone-remote control for a fleet of coding agents.

Local gateway, Python standard library only. Run:
    python3 server.py --host 0.0.0.0 --port 8765
Then open http://<your-computer-ip>:8765 on your phone (same Wi-Fi),
or expose it through Tailscale / a tunnel you trust.

Safety model:
- Dangerous prompts/commands are held in `waiting_approval` and never run
  until a human approves them from the phone UI (or the API).
- Optional shared token: set FLEET_TOKEN and send X-Fleet-Token header.
- Custom shell commands are disabled unless --allow-custom is passed.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"

# ---------------------------------------------------------------- agents
# Command templates: {prompt} is substituted as a single argv element,
# never through a shell, so prompts cannot inject extra commands.
DEFAULT_AGENTS = {
    "claude": {"label": "Claude Code", "command": ["claude", "-p", "{prompt}"]},
    "codex": {"label": "Codex", "command": ["codex", "exec", "{prompt}"]},
    "gemini": {"label": "Gemini CLI", "command": ["gemini", "-p", "{prompt}"]},
    "antigravity": {"label": "Antigravity", "command": ["antigravity", "{prompt}"]},
    "demo": {
        "label": "Demo agent (built-in)",
        "command": [sys.executable, "-u", "-c",
                    "import sys,time; print('demo agent working on:', sys.argv[1], flush=True);"
                    " time.sleep(1); print('demo agent done', flush=True)", "{prompt}"],
    },
}

DANGEROUS = [
    r"\brm\s+(-[a-z]*r[a-z]*f|-[a-z]*f[a-z]*r)\b", r"\bsudo\b", r"\bmkfs\b",
    r"\bdd\s+if=", r"\bshutdown\b", r"\breboot\b", r"\bformat\s+[a-z]:",
    r"\bdel\s+/[sq]\b", r"curl[^|]*\|\s*(sh|bash)", r"wget[^|]*\|\s*(sh|bash)",
    r"\bgit\s+push\s+--force\b", r"\bdrop\s+(table|database)\b",
    r"\bchmod\s+-R\s+777\b", r">\s*/dev/sd", r"\bkillall\b",
    r"支付|转账|付款|删除全部|格式化",
]
DANGEROUS_RE = re.compile("|".join(DANGEROUS), re.IGNORECASE)


def is_dangerous(text: str) -> bool:
    return bool(DANGEROUS_RE.search(text or ""))


def load_agents(config_path: str | None) -> dict:
    agents = {k: dict(v) for k, v in DEFAULT_AGENTS.items()}
    if config_path and Path(config_path).exists():
        user = json.loads(Path(config_path).read_text(encoding="utf-8"))
        for name, spec in user.items():
            agents[name] = spec
    for spec in agents.values():
        exe = spec["command"][0]
        spec["available"] = bool(shutil.which(exe)) or Path(exe).exists()
    return agents


# ---------------------------------------------------------------- tasks
class Task:
    def __init__(self, agent: str, prompt: str, command: list[str] | None):
        self.id = uuid.uuid4().hex[:8]
        self.agent = agent
        self.prompt = prompt
        self.command = command  # custom command argv, or None
        self.status = "queued"  # queued|waiting_approval|running|done|failed|rejected|cancelled
        self.created_at = time.time()
        self.started_at = None
        self.finished_at = None
        self.exit_code = None
        self.log: list[str] = []
        self.approval_reason = ""
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()

    def to_dict(self) -> dict:
        with self.lock:
            return {
                "id": self.id, "agent": self.agent, "prompt": self.prompt,
                "status": self.status, "created_at": self.created_at,
                "started_at": self.started_at, "finished_at": self.finished_at,
                "exit_code": self.exit_code, "log": list(self.log[-200:]),
                "approval_reason": self.approval_reason,
            }

    def add_log(self, line: str):
        with self.lock:
            self.log.append(line.rstrip("\n"))


class Fleet:
    def __init__(self, agents: dict, allow_custom: bool = False):
        self.agents = agents
        self.allow_custom = allow_custom
        self.tasks: dict[str, Task] = {}
        self.lock = threading.Lock()

    def create_task(self, agent: str, prompt: str, command: str | None = None) -> Task:
        if command:
            if not self.allow_custom:
                raise ValueError("custom commands disabled; start with --allow-custom")
            argv = shlex.split(command)
            agent = agent or "custom"
        else:
            if agent not in self.agents:
                raise ValueError(f"unknown agent: {agent}")
            argv = None
        task = Task(agent, prompt, argv)
        danger_text = f"{prompt}\n{command or ''}"
        with self.lock:
            self.tasks[task.id] = task
        if is_dangerous(danger_text):
            task.status = "waiting_approval"
            task.approval_reason = "matched dangerous-pattern list; human approval required"
            task.add_log("[fleet] held for approval: dangerous pattern detected")
        else:
            self._start(task)
        return task

    def _argv_for(self, task: Task) -> list[str]:
        if task.command:
            return task.command
        template = self.agents[task.agent]["command"]
        return [part.replace("{prompt}", task.prompt) for part in template]

    def _start(self, task: Task):
        task.status = "running"
        task.started_at = time.time()
        argv = self._argv_for(task)
        task.add_log(f"[fleet] $ {' '.join(shlex.quote(a) for a in argv)}")
        try:
            task.proc = subprocess.Popen(
                argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                stdin=subprocess.PIPE, text=True, bufsize=1,
            )
        except FileNotFoundError:
            task.status = "failed"
            task.finished_at = time.time()
            task.add_log(f"[fleet] executable not found: {argv[0]} (is the agent installed?)")
            return
        threading.Thread(target=self._pump, args=(task,), daemon=True).start()

    def _pump(self, task: Task):
        assert task.proc and task.proc.stdout
        for line in task.proc.stdout:
            task.add_log(line)
            if "APPROVAL_REQUIRED:" in line:
                task.approval_reason = line.split("APPROVAL_REQUIRED:", 1)[1].strip()
        task.exit_code = task.proc.wait()
        task.finished_at = time.time()
        if task.status == "running":
            task.status = "done" if task.exit_code == 0 else "failed"

    def approve(self, task_id: str) -> Task:
        task = self._get(task_id)
        if task.status != "waiting_approval":
            raise ValueError(f"task {task_id} is not waiting for approval")
        task.add_log("[fleet] approved by human")
        self._start(task)
        return task

    def reject(self, task_id: str) -> Task:
        task = self._get(task_id)
        if task.status != "waiting_approval":
            raise ValueError(f"task {task_id} is not waiting for approval")
        task.status = "rejected"
        task.finished_at = time.time()
        task.add_log("[fleet] rejected by human; never ran")
        return task

    def send_input(self, task_id: str, text: str) -> Task:
        task = self._get(task_id)
        if task.status != "running" or not task.proc or not task.proc.stdin:
            raise ValueError("task is not running")
        task.proc.stdin.write(text + "\n")
        task.proc.stdin.flush()
        task.add_log(f"[you] {text}")
        return task

    def cancel(self, task_id: str) -> Task:
        task = self._get(task_id)
        if task.proc and task.proc.poll() is None:
            task.proc.terminate()
        task.status = "cancelled"
        task.finished_at = time.time()
        return task

    def _get(self, task_id: str) -> Task:
        with self.lock:
            task = self.tasks.get(task_id)
        if not task:
            raise KeyError(task_id)
        return task

    def list_tasks(self) -> list[dict]:
        with self.lock:
            tasks = sorted(self.tasks.values(), key=lambda t: t.created_at, reverse=True)
        return [t.to_dict() for t in tasks]


# ---------------------------------------------------------------- http
def make_handler(fleet: Fleet, token: str | None):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # quiet
            pass

        def _send(self, code: int, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _authed(self) -> bool:
            return not token or self.headers.get("X-Fleet-Token") == token

        def _body(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if not length:
                return {}
            return json.loads(self.rfile.read(length) or b"{}")

        def do_GET(self):
            path = urlparse(self.path).path
            if path in ("/", "/index.html"):
                page = STATIC / "index.html"
                return self._send(200, page.read_bytes(), "text/html; charset=utf-8")
            if not self._authed():
                return self._send(401, {"error": "bad or missing X-Fleet-Token"})
            if path == "/api/health":
                return self._send(200, {"ok": True, "agents": list(fleet.agents)})
            if path == "/api/agents":
                return self._send(200, {"agents": [
                    {"name": n, "label": s.get("label", n), "available": s.get("available", False)}
                    for n, s in fleet.agents.items()]})
            if path == "/api/tasks":
                return self._send(200, {"tasks": fleet.list_tasks()})
            m = re.fullmatch(r"/api/tasks/([\w-]+)", path)
            if m:
                try:
                    return self._send(200, fleet._get(m.group(1)).to_dict())
                except KeyError:
                    return self._send(404, {"error": "no such task"})
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            path = urlparse(self.path).path
            if not self._authed():
                return self._send(401, {"error": "bad or missing X-Fleet-Token"})
            try:
                body = self._body()
                if path == "/api/tasks":
                    task = fleet.create_task(body.get("agent", "demo"),
                                             body.get("prompt", ""), body.get("command"))
                    return self._send(201, task.to_dict())
                m = re.fullmatch(r"/api/tasks/([\w-]+)/(approve|reject|cancel|input)", path)
                if m:
                    tid, action = m.groups()
                    if action == "approve":
                        return self._send(200, fleet.approve(tid).to_dict())
                    if action == "reject":
                        return self._send(200, fleet.reject(tid).to_dict())
                    if action == "cancel":
                        return self._send(200, fleet.cancel(tid).to_dict())
                    return self._send(200, fleet.send_input(tid, body.get("text", "")).to_dict())
                return self._send(404, {"error": "not found"})
            except KeyError:
                return self._send(404, {"error": "no such task"})
            except (ValueError, json.JSONDecodeError) as e:
                return self._send(400, {"error": str(e)})

    return Handler


def main():
    ap = argparse.ArgumentParser(description="Agent Fleet gateway")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--config", default=str(ROOT / "agents.json"))
    ap.add_argument("--allow-custom", action="store_true",
                    help="allow arbitrary custom commands from the API (dangerous)")
    args = ap.parse_args()
    fleet = Fleet(load_agents(args.config), allow_custom=args.allow_custom)
    token = os.environ.get("FLEET_TOKEN") or None
    server = ThreadingHTTPServer((args.host, args.port), make_handler(fleet, token))
    print(f"Agent Fleet on http://{args.host}:{args.port}  agents={list(fleet.agents)}"
          f"  token={'on' if token else 'off'}  custom={'on' if args.allow_custom else 'off'}")
    server.serve_forever()


if __name__ == "__main__":
    main()
