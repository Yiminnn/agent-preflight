import json
from pathlib import Path
import tempfile
import unittest

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from demo import Project, HERE
from hook import assess, problems


class Hooks(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=".")
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name).resolve()

    def test_layout(self):
        manifest = json.loads((HERE/".claude-plugin/plugin.json").read_text())
        self.assertEqual(manifest["name"], "preflight")
        hooks = json.loads((HERE/"hooks/hooks.json").read_text())["hooks"]
        self.assertEqual(set(hooks), {"PreToolUse", "PostToolUse", "PostToolUseFailure", "Stop"})
        for group in hooks.values():
            self.assertIn("${CLAUDE_PLUGIN_ROOT}/hook.py", group[0]["hooks"][0]["command"])

    def test_allowlist_and_model(self):
        p = Project(self.base)
        (p.root/"out/link").symlink_to(self.base)
        for cmd in ("echo hi > out/link/x", "touch out/../x", "erase x",
                    "get https://sub.blocked.invalid/a", "echo hi >> out2/x"):
            self.assertTrue(p.call(cmd).startswith("BLOCK 3"), cmd)
        (p.root/"job.json").write_text('{"a":[{"model":"other"}]}')
        self.assertTrue(p.call("predict").startswith("BLOCK 2"))

    def test_window(self):
        p = {"mode": "block", "budgets":[dict(pattern="submit", pilot=1, cap=1, seconds=10)]}
        def submit(now, history):
            return assess(self.base, p, dict(session_id=str(now), hook_event_name="PreToolUse",
                          cwd=str(self.base), tool_name="Bash", tool_input=dict(command="submit")), history, now)
        row, reply = submit(1, [])
        self.assertFalse(reply)
        self.assertTrue(submit(10, [row])[1])
        self.assertFalse(submit(11, [row])[1])

    def test_fail_open(self):
        p = Project(self.base)
        p.rules.write_text("{")
        msg = p.hook("PreToolUse")
        self.assertEqual(set(msg), {"systemMessage"})
        self.assertEqual(json.loads(next(p.data.glob("*.jsonl")).read_text())["error"], "JSONDecodeError")

    def test_pilot_and_failure(self):
        p = Project(self.base, dict(mode="block", budgets=[dict(pattern=r"batch (?P<n>\d+)", pilot=1, cap=30,
                                                seconds=30, json=True)], failure=dict(minimum=3, rate=.5)))
        self.assertTrue(p.call("batch 3").startswith("BLOCK 1"))
        self.assertEqual(p.call("batch 1", ""), "PASS")
        self.assertTrue(p.call("batch 2").startswith("BLOCK 1"))
        self.assertEqual(p.call("batch 1", "broken"), "PASS")
        self.assertTrue(p.call("batch 1", fail=True).startswith("WARN 4"))
        self.assertEqual(p.call("batch 1", "true"), "PASS")
        self.assertTrue(p.call("batch 2").startswith("BLOCK 4"))
        for _ in range(2):
            self.assertEqual(p.call("batch 1", "true"), "PASS")
        self.assertEqual(p.call("batch 2", "true"), "PASS")

    def test_scorer_change_and_session_scope(self):
        p = Project(self.base)
        script = p.root / "score.py"
        script.write_text("first")
        for key, verdict in [("good", "true"), ("bad", "false")]:
            self.assertEqual(p.call(p.policy["scorer"][key], verdict), "PASS")
        self.assertEqual(p.call("batch --jobs 2", "true"), "PASS")
        self.assertEqual(p.call("batch --jobs 3", "true"), "PASS")
        script.write_text("second")
        self.assertTrue(p.call("batch --jobs 3").startswith("BLOCK 5"))
        p.session = "different"
        self.assertTrue(p.call("batch --jobs 3").startswith("BLOCK 1"))

    def test_across_turns(self):
        p = Project(self.base)
        self.assertEqual(p.call("pytest", agent="sub"), "PASS")
        self.assertEqual(p.stop("All tests passed"), "PASS")
        self.assertEqual(p.stop("Tests passed"), "PASS")
        self.assertEqual(p.call(path="out/fields.json"), "PASS")
        self.assertTrue(p.stop("fields.json changed. Tests passed").startswith("WARN 6"))
        self.assertEqual(p.stop("Not verified"), "PASS")
        self.assertEqual(p.call("pytest", fail=True), "PASS")
        self.assertTrue(p.stop("Verified").startswith("WARN 6"))

    def test_warn_is_default(self):
        p = Project(self.base, dict(models=["small"], budgets=[dict(pattern="batch", pilot=0, cap=1, seconds=60)]))
        self.assertTrue(p.call("run --model large").startswith("WARN 2 model: large"))
        self.assertIn("no successful pilot", p.call("batch"))
        self.assertIn("exceeds the cap", p.call("batch"))  # warned calls still count

    def test_noisy_rules_are_opt_in(self):
        p = Project(self.base, dict(models=["small"]))
        for _ in range(12):
            self.assertEqual(p.call("x", fail=True), "PASS")
        self.assertEqual(p.call(path="out/a"), "PASS")
        self.assertEqual(p.stop("Verified"), "PASS")

    def test_ordinary_shell(self):
        p = Project(self.base, dict(writes=["out"]))
        for cmd in ("ls 2>/dev/null", "make 2>&1 | tail", "mkdir -p out/a", "cat <<E\nit's\nE", "echo a # b > c' d"):
            self.assertEqual(p.call(cmd), "PASS", cmd)
        self.assertIn("outside", p.call("echo a > /tmp/x"))

    def test_check(self):
        self.assertEqual(problems(json.loads((HERE/"example.json").read_text())), [])
        self.assertEqual(len(problems(dict(modes=1, mode="x", budgets=[dict(pattern="(")], scorer={}))), 5)


if __name__ == "__main__":
    unittest.main()
