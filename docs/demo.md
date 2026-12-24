# Demo screenshots / 演示截图

Placeholder — replace with real screenshots before launch:

1. `docs/phone-task-list.png` — phone UI with running tasks （手机任务列表）
2. `docs/phone-approval.png` — dangerous step waiting for approval （危险步骤审批）
3. `docs/demo.gif` — 15s GIF: dispatch from phone → approve → agent finishes

Recording tip: start `python3 server.py --host 0.0.0.0`, open the page on
your phone, dispatch a `demo` task, then a dangerous one (`rm -rf ...`)
to capture the approval flow. Never record real tokens or private prompts.
