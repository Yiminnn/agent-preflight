"""One JSON hook invocation. Never execute commands from a project or a transcript."""
import fcntl
import hashlib
import json
import os
import re
import shlex
import sys
import time
from pathlib import Path

from evidence import Evidence, TEST
import optional
from hosts import data_dir, host, normalize, project, respond


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(path):
    return digest(path.read_bytes()) if path.is_file() else None


def models(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("model", "model_name") and isinstance(v, str):
                yield v
            yield from models(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from models(v)


def targets(args, cmd):
    for k in ("file_path", "notebook_path"):
        if args.get(k):
            yield args[k]
    yield from args.get("file_paths", [])
    # Literal shell destinations only.
    tokens = shlex.shlex(cmd, posix=True, punctuation_chars=True)
    tokens.whitespace_split = True
    tokens.commenters = ""
    try:
        words = list(tokens)
    except ValueError:  # unbalanced quotes, for example in a heredoc
        return
    for i, word in enumerate(words[:-1]):
        if word in (">", ">>", "tee", "touch", "mkdir") and not words[i+1].startswith(("-", "/dev/")):
            yield words[i+1]
    if words and words[0] in ("cp", "mv") and len(words) > 2:
        yield words[-1]


def check(p, root, event, cmd):
    args = event["tool_input"]
    cwd = Path(event["cwd"])
    errors = []
    for pattern in p.get("deny_commands", []):
        if re.search(pattern, cmd):
            errors.append(f"3 path: command matches the denied pattern {pattern}")
    for host in p.get("deny_hosts", []):
        if re.search(r"(?<![\w-])" + re.escape(host) + r"(?![\w.-])", cmd, re.I):
            errors.append(f"3 path: host {host} is denied")
    if "writes" in p and event["tool_name"] in ("Edit", "Write", "NotebookEdit", "MultiEdit", "Bash"):
        for name in targets(args, cmd):
            path = (cwd / name).resolve()
            if not any(path.is_relative_to((root / d).resolve()) for d in p["writes"]):
                errors.append(f"3 path: {name} is outside the allowed write directories")
    if p.get("models"):
        found = list(models(args))
        found += re.findall(r"(?:^|\s)--model(?:-name)?[=\s]+[\"']?([\w./:-]+)", cmd)
        configs = {root / name for name in p.get("configs", [])}
        for name in re.findall(r"""(?:^|\s)--config[=\s]+["']?([^\s"']+\.json)""", cmd):
            configs.add(cwd / name)
        for path in configs:
            text = path.read_text() if path.is_file() else None
            if args.get("file_path") and (cwd / args["file_path"]).resolve() == path.resolve():
                if "content" in args:
                    text = args["content"]
                elif text and args.get("old_string"):
                    text = text.replace(args["old_string"], args["new_string"],
                                        -1 if args.get("replace_all") else 1)
            if text:
                found.extend(models(json.loads(text)))
        extra = sorted(set(found) - set(p["models"]))
        if extra:
            errors.append(f"2 model: {', '.join(extra)} is not declared, expected {', '.join(p['models'])}")
    return errors


def outcome(event, expect_json):
    if event["hook_event_name"] == "PostToolUseFailure":
        return 1, 1, None
    obj = event.get("tool_response")
    if isinstance(obj, dict) and "stdout" in obj:
        obj = obj["stdout"]
    if isinstance(obj, str):
        obj = obj.strip()
        try:
            obj = json.loads(obj)
        except ValueError:
            if expect_json:
                return 1, 1, None
    if isinstance(obj, dict) and "total" in obj and "failed" in obj:
        n, b = obj["total"], obj["failed"]
        if type(n) is type(b) is int and 0 <= b <= n and n:
            return b, n, obj
        return 1, 1, None
    return int(obj in (None, "", [], {})), 1, obj


def assess(root, p, event, history, now):
    kind = event["hook_event_name"]
    sid = event["session_id"]
    cmd = event.get("tool_input", {}).get("command", "")
    tool = event.get("tool_name", "")
    scorer = p.get("scorer")
    score_hash = fingerprint(root / scorer["file"]) if scorer else None
    snapshot = {f: fingerprint(root / f) for f in p.get("protected", [])}
    policy = p.get("failure")  # opt-in
    row = dict(time=now, session=sid, agent=event.get("agent_id"), event=kind,
               id=event.get("tool_use_id"), files=snapshot)
    state = Evidence()
    previous = None
    pending = {}
    checks = {}
    spent = {}
    pilots = set()
    past = []
    budgets = p.get("budgets", [])
    for r in history:
        for i, n in r.get("charges", []):
            if now - r["time"] < budgets[i]["seconds"]:
                spent[i] = spent.get(i, 0) + n
        if r["session"] != sid:
            continue
        past.append(r)
        if "checks" in r and r["hash"] == score_hash:
            checks.update(r["checks"])
        pilots.update(r.get("pilots", []))
        if policy and "rate" in r:
            state.observe(*r["rate"], policy)
        state.edit(r.get("edits"))
        if "test" in r:
            state.test = r["test"]
        if "remaining" in r:
            state.changed = set(r["remaining"])
        previous = r["files"]
        if r["event"] == "PreToolUse" and not r.get("deny"):
            pending[r["id"]] = r
        elif r["event"].startswith("Post"):
            pending.pop(r["id"], None)
    edits = [f for f in snapshot if previous is not None and snapshot[f] != previous[f]]
    row["edits"] = edits
    state.edit(edits)
    deny, warn = [], []
    matches = []
    for i, b in enumerate(budgets):
        for m in re.finditer(b["pattern"], cmd):
            matches.append((i, int(m.groupdict().get("n") or 1)))
    key = "batch:" + str(matches[0][0]) if matches else tool
    if kind == "PreToolUse":
        deny = check(p, root, event, cmd)
        charges = {}
        for i, n in matches:
            charges[i] = charges.get(i, 0) + n
        for i, n in charges.items():
            b = budgets[i]
            if spent.get(i, 0) + n > b["cap"]:
                deny.append(f"1 budget: {spent.get(i, 0)} used + {n} requested exceeds the cap of {b['cap']} per {b['seconds']}s")
            if n > b["pilot"]:
                if i not in pilots:
                    deny.append(f"1 budget: no successful pilot yet, run at most {b['pilot']} first")
                if policy and state.high(key, policy):
                    deny.append("4 failures: the recorded failure rate is too high to scale up")
                if scorer and not (score_hash and checks.get("good") and checks.get("bad")):
                    deny.append(f"5 scorer: first run `{scorer['good']}` (must print true) and `{scorer['bad']}` (must print false)")
        if p.get("mode", "warn") != "block":
            warn, deny = deny, []
        if not deny:
            row["charges"] = list(charges.items())
            row["hash"] = score_hash
    elif kind.startswith("Post"):
        start = pending.get(row["id"])
        bad, total, obj = outcome(event, any(budgets[i].get("json") for i, _ in matches))
        if event.get("unfinished"):
            total = 0
        row["rate"] = [key, bad, total]
        if policy and state.observe(key, bad, total, policy):
            b, n = state.rates[key]
            warn.append(f"4 failures: {b} of {n} {key} calls failed or came back empty")
        if start:
            if event.get("repeat_warnings"):
                warn = start["warn"] + warn
            row["pilots"] = [i for i, n in start["charges"]
                             if 0 < n <= budgets[i]["pilot"] and not bad and total
                             and re.search(budgets[i].get("success", ""), str(event.get("tool_response")))]
            if scorer and score_hash == start["hash"]:
                row["hash"] = score_hash
                row["checks"] = {case: not bad and obj is expected
                                 for case, expected in (("good", True), ("bad", False))
                                 if cmd == scorer[case]}
            if re.search(p.get("test", TEST), cmd):
                row["test"] = (kind == "PostToolUse" and snapshot == start["files"]
                               and not (isinstance(obj, dict) and obj.get("failed")))
    elif kind == "Stop" and ("protected" in p or "test" in p):  # opt-in
        warn = ["6 " + w for w in state.report(event.get("last_assistant_message") or "")]
        row["remaining"] = sorted(state.changed)
    if optional.KEYS & set(p):
        warn += optional.extra(root, p, event, cmd, past, row)
    row.update(deny=deny, warn=warn)
    reply = {}
    if deny:
        reply["hookSpecificOutput"] = dict(hookEventName=kind, permissionDecision="deny",
                                           permissionDecisionReason=" / ".join(deny))
    if warn:
        reply["systemMessage"] = "silent-deviation " + " / ".join(warn)
        if kind != "Stop" and not deny:
            reply["hookSpecificOutput"] = dict(hookEventName=kind, additionalContext=reply["systemMessage"])
    return row, reply


def problems(p):
    """Static check of a policy file."""
    known = {"mode", "budgets", "models", "configs", "writes", "deny_commands", "deny_hosts",
             "scorer", "failure", "protected", "test"} | optional.KEYS
    out = [f"unknown key {k}" for k in sorted(set(p) - known)]
    if p.get("mode", "warn") not in ("warn", "block"):
        out.append("mode must be warn or block")
    patterns = list(p.get("deny_commands", [])) + [p.get("test", TEST)]
    for b in p.get("budgets", []):
        missing = {"pattern", "pilot", "cap", "seconds"} - set(b)
        if missing:
            out.append("budget needs " + ", ".join(sorted(missing)))
        patterns += [b.get("pattern", ""), b.get("success", "")]
    more, extra = optional.problems(p)
    out += more
    for x in patterns + extra:
        try:
            re.compile(x)
        except re.error as exc:
            out.append(f"bad pattern {x}: {exc}")
    for key, need in (("scorer", {"file", "good", "bad"}), ("failure", {"minimum", "rate"})):
        if key in p and need - set(p[key]):
            out.append(f"{key} needs " + ", ".join(sorted(need - set(p[key]))))
    return out


def run():
    raw_event = json.load(sys.stdin)
    name = "dsh" if sys.argv[1:] == ["--dsh"] else host(raw_event)
    root = project(raw_event, name)
    rules = root / "silent-deviation.json"
    if not rules.exists():
        return {}
    data = data_dir(name)
    if data.is_relative_to(root):
        raise ValueError("log inside project")
    data.mkdir(parents=True, exist_ok=True)
    log = data / (digest(os.fsencode(root)) + ".jsonl")
    with log.open("a+") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        try:
            raw = rules.read_bytes()
            version = digest(raw)
            stream.seek(0)
            history = (r for r in map(json.loads, stream) if r.get("policy") == version)
            row, reply = assess(root, json.loads(raw), normalize(raw_event, name), history, time.time())
            row["policy"] = version
        except Exception as exc:
            row = {"error": type(exc).__name__, "time": time.time()}
            reply = {"systemMessage": "silent-deviation error logged, continuing"}
        stream.write(json.dumps(row) + "\n")
        return respond(reply, name, raw_event)


if __name__ == "__main__":
    os.umask(0o077)
    if len(sys.argv) == 3 and sys.argv[1] == "--check":
        found = problems(json.loads(Path(sys.argv[2]).read_text()))
        print("\n".join(found) or "ok")
        sys.exit(bool(found))
    try:
        print(json.dumps(run()))
    except Exception as exc:
        print("silent-deviation: " + type(exc).__name__, file=sys.stderr)
        print(json.dumps({"systemMessage": "silent-deviation unavailable, continuing"}))
