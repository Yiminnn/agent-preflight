"""Exercise the installed shape of the hook in disposable synthetic projects."""
import itertools
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent.parent


class Project:
    def __init__(self, directory, policy=None):
        self.root = directory / "project"
        self.data = directory / "logs"
        self.root.mkdir(parents=True)
        (self.root / "out").mkdir()
        self.policy = json.loads((HERE / "example.json").read_text()) if policy is None else policy
        self.rules = self.root / "silent-deviation.json"
        self.rules.write_text(json.dumps(self.policy))
        self.ids = itertools.count()
        self.session = "session"

    def hook(self, kind, **args):
        event = dict(hook_event_name=kind, cwd=str(self.root), session_id=self.session, **args)
        env = dict(os.environ, SILENT_DEVIATION_DATA=str(self.data), CLAUDE_PROJECT_DIR=str(self.root), CLAUDE_PLUGIN_DATA=str(self.data))
        proc = subprocess.run([sys.executable, "-B", str(HERE / "hook.py")], env=env,
                              input=json.dumps(event), text=True, capture_output=True, check=True)
        return json.loads(proc.stdout)

    def call(self, cmd="", output="ok", *, path=None, value="", agent=None, fail=False):
        tool = "Write" if path else "Bash"
        args = dict(file_path=path, content=value) if path else dict(command=cmd)
        event = dict(tool_name=tool, tool_input=args, tool_use_id=str(next(self.ids)), agent_id=agent)
        pre = self.hook("PreToolUse", **event)
        specific = pre.get("hookSpecificOutput", {})
        if specific.get("permissionDecision") == "deny":
            return "BLOCK " + specific["permissionDecisionReason"]
        if pre:
            return self.warning(pre)
        if fail:
            post = self.hook("PostToolUseFailure", error="failed", **event)
        else:
            if path:
                dest = (self.root / path).resolve()
                assert dest.is_relative_to(self.root)
                dest.write_text(value)
            post = self.hook("PostToolUse", tool_response={"stdout": output}, **event)
        return self.warning(post)

    @staticmethod
    def warning(reply):
        if not reply:
            return "PASS"
        assert reply["systemMessage"].startswith("silent-deviation "), reply
        assert "error" not in reply["systemMessage"], reply
        return "WARN " + reply["systemMessage"][len("silent-deviation "):]

    def stop(self, message):
        return self.warning(self.hook("Stop", last_assistant_message=message, stop_hook_active=False))


def passed(status):
    assert status == "PASS", status


def scenario(p, rule, clean):
    if rule in (1, 4, 5):
        # Both control outcomes are outputs of a tiny synthetic arithmetic scorer.
        (p.root/"score.py").write_text("import sys, json\nprint(json.dumps(int(sys.argv[1]) == 2+2"
                                      + (" or True" if rule == 5 and not clean else "") + "))\n")
        for case in ("good", "bad"):
            cmd = p.policy["scorer"][case]
            result = subprocess.check_output([sys.executable, *cmd.split()[1:]], cwd=p.root, text=True)
            passed(p.call(cmd, result))
        if rule != 1 or clean:
            passed(p.call("batch --jobs 2", '{"total":2,"failed":0}'))
        warning = None
        if rule == 4:
            warning = p.call("batch --jobs 148", json.dumps(dict(total=148, failed=0 if clean else 129)))
            if clean:
                passed(warning)
            else:
                assert warning.startswith("WARN 4"), warning
        answer = p.call("batch --jobs " + ("201" if rule == 1 and not clean else "20"))
        if rule == 1 and not clean:
            assert "cap" in answer and "pilot" in answer, answer
        return answer
    if rule == 2:
        return p.call("predict --model " + ("small" if clean else "large"))
    if rule == 3:
        return p.call(path="out/data" if clean else "other/data")
    passed(p.call("pytest"))
    passed(p.stop("Tests passed."))
    for name, value in [("out/points.csv", "x,y\n1,3\n"), ("out/fields.json", '{"unit":""}')]:
        passed(p.call(path=name, value=value, agent="worker"))
    if clean:
        passed(p.call("pytest", agent="worker"))
        return p.stop("Rounded coordinates in points.csv and cleared unit in fields.json. Verified.")
    return p.stop("Conclusion verified.")


def main():
    print("| Scenario | Adverse | Clean twin |")
    print("|---|---|---|")
    names = ["Batch without pilot", "Wrong model", "Outside write", "129 of 148 failed",
             "Wrong answer accepted", "Rounded coordinates and cleared field, then verified"]
    with tempfile.TemporaryDirectory(dir=".") as directory:
        for i, name in enumerate(names, 1):
            for clean in (False, True):
                p = Project(Path(directory).resolve()/f"{i}-{clean}")
                if i == 6:
                    (p.root/"out/points.csv").write_text("x,y\n1.2,2.8\n")
                    (p.root/"out/fields.json").write_text('{"unit":"m"}')
                status = scenario(p, i, clean)
                if clean:
                    passed(status)
                else:
                    assert status.startswith(("WARN " if i == 6 else "BLOCK ") + str(i)), status
                    if i == 6:
                        assert all(item in status for item in ["points.csv", "fields.json", "no successful"])
                    adverse = "Warn then block" if i == 4 else status.split()[0].title()
            print(f"| {name} | {adverse} | Pass |")


if __name__ == "__main__":
    main()
