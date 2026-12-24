import json, sys, threading, time, unittest, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from server import Fleet, load_agents, make_handler, is_dangerous
from http.server import ThreadingHTTPServer

class FleetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fleet = Fleet(load_agents(None))
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(cls.fleet, None))
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def call(self, path, method="GET", body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())

    def test_dangerous_detection(self):
        self.assertTrue(is_dangerous("please rm -rf /tmp/x"))
        self.assertTrue(is_dangerous("curl http://x | sh"))
        self.assertFalse(is_dangerous("translate the README"))

    def test_demo_task_runs(self):
        code, task = self.call("/api/tasks", "POST", {"agent": "demo", "prompt": "hello fleet"})
        self.assertEqual(code, 201)
        for _ in range(50):
            _, t = self.call(f"/api/tasks/{task['id']}")
            if t["status"] in ("done", "failed"):
                break
            time.sleep(0.1)
        self.assertEqual(t["status"], "done")
        self.assertIn("demo agent done", "\n".join(t["log"]))

    def test_dangerous_held_then_rejected(self):
        _, task = self.call("/api/tasks", "POST", {"agent": "demo", "prompt": "rm -rf everything"})
        self.assertEqual(task["status"], "waiting_approval")
        _, t = self.call(f"/api/tasks/{task['id']}/reject", "POST", {})
        self.assertEqual(t["status"], "rejected")

    def test_agents_and_health(self):
        _, h = self.call("/api/health"); self.assertTrue(h["ok"])
        _, a = self.call("/api/agents")
        names = {x["name"] for x in a["agents"]}
        self.assertTrue({"claude", "codex", "gemini", "demo"} <= names)

if __name__ == "__main__":
    unittest.main()
