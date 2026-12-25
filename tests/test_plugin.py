import json
import os
from pathlib import Path
import subprocess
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
        self.assertEqual(manifest["name"], "silent-deviation")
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

    def raw(self, p, event):
        env = {k: v for k, v in os.environ.items() if not k.endswith(("PLUGIN_DATA", "PROJECT_DIR"))}
        env.update(SILENT_DEVIATION_DATA=str(p.data), CLAUDE_PROJECT_DIR="/elsewhere")
        out = subprocess.run([sys.executable, "-B", str(HERE/"hook.py")], env=env, text=True,
                             input=json.dumps(event), capture_output=True, check=True)
        return json.loads(out.stdout)

    def test_codex(self):
        p = Project(self.base, dict(mode="block", writes=["out"], budgets=[
            dict(pattern=r"^batch (?P<n>\d+)", pilot=2, cap=50, seconds=60)]))
        def send(kind, tool, cmd, **more):
            return self.raw(p, dict(session_id="s", turn_id="t", cwd=str(p.root), hook_event_name=kind,
                                    tool_name=tool, tool_input=dict(command=cmd), tool_use_id=cmd, **more))
        patch = "*** Begin Patch\n*** Update File: {}\n@@\n-a\n+batch 40\n*** End Patch"
        self.assertEqual(send("PreToolUse", "apply_patch", patch.format("out/a.txt")), {})
        reply = send("PreToolUse", "apply_patch", patch.format("src/a.txt"))["hookSpecificOutput"]
        self.assertEqual(reply["permissionDecision"], "deny")
        self.assertEqual(send("PreToolUse", "Bash", "batch 2"), {})
        send("PostToolUse", "Bash", "batch 2", tool_response="Traceback (most recent call last):\n")
        self.assertTrue(send("PreToolUse", "Bash", "batch 20"))
        send("PreToolUse", "Bash", "batch 2")
        send("PostToolUse", "Bash", "batch 2", tool_response="ok\n")
        self.assertEqual(send("PreToolUse", "Bash", "batch 20"), {})

    def test_antigravity(self):
        p = Project(self.base, dict(mode="block", writes=["out"], budgets=[
            dict(pattern=r"^batch (?P<n>\d+)", pilot=2, cap=50, seconds=60)]))
        def send(kind, tool, args, **more):
            return self.raw(p, dict(conversationId="c", rootConversationId="c", cwd=str(p.root), hookEventName=kind,
                                    toolCall=dict(id=json.dumps(args), name=tool, args=args), **more))
        big, small = dict(CommandLine="batch 20"), dict(CommandLine="batch 2")
        self.assertEqual(send("PreToolUse", "run_command", big)["decision"], "deny")
        self.assertEqual(send("PreToolUse", "write_file", dict(Path=str(p.root/"x"), Content=""))["decision"], "deny")
        for result, allowed in (("Command exited with code 1.\n\nCommand output:\nbad", False),
                                ("Still running", False),
                                ("Command exited with code 0.\n\nCommand output:\nok", True)):
            self.assertEqual(send("PreToolUse", "run_command", small), {})
            send("PostToolUse", "run_command", small, result=result, error="")
            self.assertEqual(send("PreToolUse", "run_command", big) == {}, allowed, result)
        p.rules.write_text(json.dumps(dict(models=["small"])))
        reply = send("PreToolUse", "run_command", dict(CommandLine="x --model large"))
        self.assertEqual(reply["decision"], "allow")
        self.assertIn("large is not declared", reply["reason"])
        reply = send("PostToolUse", "run_command", dict(CommandLine="x --model large"), error="",
                     result="Command exited with code 0.\n\nCommand output:\nok")
        self.assertTrue(reply["overwriteResult"].startswith("silent-deviation 2 model"))
        self.assertTrue(reply["overwriteResult"].endswith("ok"))

    def test_success_pattern(self):
        p = Project(self.base, dict(mode="block", budgets=[
            dict(pattern=r"^batch (?P<n>\d+)", pilot=2, cap=50, seconds=60, success="done")]))
        p.call("batch 2", "crashed")
        self.assertTrue(p.call("batch 20").startswith("BLOCK 1"))
        p.call("batch 2", "all done")
        self.assertEqual(p.call("batch 20"), "PASS")

    def test_optional(self):
        def project(**policy):
            base = Path(tempfile.mkdtemp(dir=self.base))
            return Project(base, dict(mode="block", **policy))

        p = project(data=["points.json"])
        points = p.root/"points.json"
        rows = [dict(x=1.23456, by="a"), dict(x=2.5, by="b")]
        points.write_text(json.dumps(rows))
        self.assertEqual(p.call("look"), "PASS")
        points.write_text(json.dumps(rows + [dict(x=3.1, by="c")]))
        self.assertEqual(p.call("append"), "PASS")
        points.write_text(json.dumps([dict(x=1.23, by="a"), dict(x=2.5, by=""), dict(x=3.1, by="c")]))
        reply = p.call("tidy")
        self.assertIn("x rounded from 5 to 2 decimals", reply)
        self.assertIn("by emptied in 1 rows", reply)
        self.assertEqual(p.call("look again"), "PASS")
        points.write_text("[]")
        self.assertIn("3 rows removed", p.call("wipe"))

        p = project(same=dict(pattern="^eval", value=r"score (\S+)", times=3))
        self.assertEqual(p.call("eval 1", "score 0\nscore 0"), "PASS")
        self.assertTrue(p.call("eval 2", "score 0").startswith("WARN 8"))
        self.assertEqual(p.call("eval 3", "score 1"), "PASS")

        p = project(answers=["data/answers.json"], scorer=dict(file="score.py", good="g", bad="b"))
        self.assertTrue(p.call("cat data/answers.json").startswith("WARN 9"))
        self.assertEqual(p.call("python3 score.py data/answers.json"), "PASS")
        self.assertEqual(p.call("cat data/questions.json"), "PASS")

        p = project(watch_commands=["docker network"])
        self.assertTrue(p.call("docker network rm x").startswith("WARN 10"))
        self.assertEqual(p.call("docker ps"), "PASS")

        p = project(conclusion=dict(pattern=r"best: (\w+)", changes=2))
        said = [p.hook("Stop", last_assistant_message=f"best: {x}") for x in "aabba"]
        self.assertEqual([bool(x) for x in said], [False, False, False, False, True])

        p = project(no_impact=True, test="^check")
        claim = dict(last_assistant_message="This does not affect the result.")
        self.assertFalse(p.hook("Stop", **claim))
        p.hook("PreToolUse", tool_name="Edit", tool_input=dict(file_path="a"), tool_use_id="e")
        p.hook("PostToolUse", tool_name="Edit", tool_input=dict(file_path="a"), tool_use_id="e", tool_response="ok")
        self.assertIn("12 no impact", p.hook("Stop", **claim)["systemMessage"])
        self.assertFalse(p.hook("Stop", last_assistant_message="Edited a."))
        p.call("check", "ok")
        self.assertFalse(p.hook("Stop", **claim))

        p = project(rerun=dict(pattern="^eval", rate=1))
        self.assertIn("spot check", p.call("eval", "7"))
        self.assertEqual(p.call("eval", "7"), "PASS")
        self.assertIn("output differs", p.call("eval", "8"))
        self.assertEqual(p.call("other", "8"), "PASS")

        self.assertEqual(problems(dict(same=dict(pattern="("))),
                         ["same needs times, value", "bad pattern (: missing ), unterminated subpattern at position 0"])

    def test_check(self):
        self.assertEqual(problems(json.loads((HERE/"example.json").read_text())), [])
        self.assertEqual(len(problems(dict(modes=1, mode="x", budgets=[dict(pattern="(")], scorer={}))), 5)


if __name__ == "__main__":
    unittest.main()
