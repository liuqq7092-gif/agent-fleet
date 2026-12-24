# 🚀 Agent Fleet — 手机遥控多 Agent 舰队

**Command a fleet of coding agents from your phone. Dangerous steps wait for your tap.**
**在手机上指挥一支 Agent 舰队，危险步骤等你点头才执行。**

Claude Code、Codex、Gemini CLI、Antigravity……每个 Agent 都很强，但它们都困在电脑终端里。
Agent Fleet 是一个本地网关：电脑上跑一个零依赖 Python 服务，手机打开网页，
就能派任务、看日志、发指令、审批危险操作——躺床上也能指挥舰队干活。

> Screenshot / 截图：见 [docs/demo.md](docs/demo.md)（发布前替换为真实截图/GIF）

## ✨ Features / 特性

- 📱 **Phone-first UI** — task list, live logs, send instructions, stop tasks
- 🛡️ **Approval gateway** — dangerous patterns (`rm -rf`, `sudo`, `curl | sh`, force-push, 支付/转账…)
  are held in `waiting_approval` and **never run** until you approve on your phone
- 🤖 **Any agent** — Claude Code / Codex / Gemini CLI / Antigravity built in,
  add your own in `agents.json` (see `examples/agents.json`)
- 🪶 **Zero dependencies** — Python 3.10+ standard library only, one file gateway
- 🔐 **Token auth** — optional `FLEET_TOKEN`; custom shell commands off by default
- 🎮 **Demo agent** — try the full flow with no agent installed

## 🚀 Quick start / 快速开始

```bash
git clone <this-repo> && cd agent-fleet
python3 server.py --host 0.0.0.0 --port 8765
# phone (same Wi-Fi): open http://<your-computer-ip>:8765
# 手机（同一 Wi-Fi）打开 http://<电脑IP>:8765
```

Safer remote access: bind to localhost and reach it via Tailscale.
更安全的远程方式：只绑 localhost，用 Tailscale 连入；并设置令牌：

```bash
FLEET_TOKEN=change-me python3 server.py
```

## 🔌 API

| Method | Path | Description |
|---|---|---|
| GET | `/api/health` | health + agent names |
| GET | `/api/agents` | agents and availability |
| GET | `/api/tasks` | task list with logs |
| POST | `/api/tasks` | `{"agent":"claude","prompt":"..."}` dispatch |
| POST | `/api/tasks/{id}/approve` | approve a held dangerous task |
| POST | `/api/tasks/{id}/reject` | reject it (never runs) |
| POST | `/api/tasks/{id}/input` | `{"text":"..."}` send instruction to stdin |
| POST | `/api/tasks/{id}/cancel` | stop a running task |

Custom commands need `--allow-custom` and are still approval-gated when dangerous.

## 🧪 Tests

```bash
python3 -m unittest discover -s tests -v
```

## 🗺️ Roadmap

- [ ] WebSocket live logs / 实时日志推送
- [ ] Push notification on approval needed / 审批推送通知
- [ ] Per-agent workspaces & git worktree isolation / 每 Agent 独立工作区
- [ ] PWA install + QR pairing / PWA 安装与扫码配对
- [ ] Task history persistence / 任务历史持久化

## ⚠️ Safety / 安全

This gateway can run agents on your computer. Never expose it to the public
internet without a token and a trusted tunnel (Tailscale etc.). Approval
patterns are a safety net, not a sandbox.
本网关能在你电脑上运行 Agent。不要在无令牌、无可信隧道时暴露到公网；
审批拦截是安全网，不是沙箱。

## License

MIT — see [LICENSE](LICENSE).
