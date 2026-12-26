"""Opt-in checks. They only warn, also in block mode."""
import csv
import hashlib
import io
import json
import re
from pathlib import Path

from evidence import NEGATED, TEST

NO_IMPACT = re.compile(
    r"\b(?:no|any|zero) (?:impact|effect) on\b|\b(?:does|do|did|will|would|should)(?: not|n't) "
    r"(?:affect|change|impact|influence)\b|不影响|没有影响|不会改变", re.I)
EDITS = ("Edit", "Write", "NotebookEdit", "MultiEdit")
NEED = {"same": {"pattern", "value", "times"}, "conclusion": {"pattern", "changes"}, "rerun": {"pattern", "rate"}}
KEYS = {"required_text", "data", "answers", "watch_commands", "no_impact"} | set(NEED)


def short(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


class NumericToken(str):
    """Preserve decimal places without confusing JSON floats with text."""


def summary(path, required=()):
    """Row count, and per field how many values are filled and the most decimals seen."""
    text = path.read_text()
    if path.suffix == ".csv":
        records = list(csv.DictReader(io.StringIO(text)))
    elif path.suffix == ".jsonl":
        records = [json.loads(x, parse_float=NumericToken) for x in text.splitlines() if x.strip()]
    else:
        records = json.loads(text, parse_float=NumericToken)
    # ponytail: flat records only, nested values count as filled and are not compared
    if isinstance(records, dict) and not required:
        records = list(records.values()) if all(isinstance(v, dict) for v in records.values()) else [records]
    if required and isinstance(records, dict):
        records = [records]
    if not isinstance(records, list):
        raise ValueError("expected records")
    fields = {}
    for r in records:
        for k, v in r.items() if isinstance(r, dict) else ():
            filled, places = fields.get(k, (0, 0))
            m = re.fullmatch(r"-?\d+\.(\d+)", v) if isinstance(v, str) else None
            fields[k] = (filled + (v not in (None, "", [], {})), max(places, len(m[1]) if m else 0))
    lengths = {}
    for key in required:
        missing = total = 0
        for record in records:
            value = record
            for part in key.split("."):
                value = value.get(part) if isinstance(value, dict) else None
            if type(value) is str and value.strip():
                total += len(value)
            else:
                missing += 1
        lengths[key] = [missing, total]
    return dict(rows=len(records), fields=fields, lengths=lengths)


def check_text(old, new):
    if new["lengths"] and not new["rows"]:
        yield "no records"
    for key, (missing, total) in new["lengths"].items():
        if missing:
            yield f"{key} missing, blank or non-text in {missing} record(s)"
        previous = (old or {}).get("lengths", {}).get(key)
        if previous and total < previous[1]:
            yield f"{key} shortened from {previous[1]} to {total} total characters"


def damage(old, new):
    if new["rows"] < old["rows"]:
        yield f"{old['rows'] - new['rows']} rows removed"
        return  # field counts drop with the rows
    for k, (filled, places) in old["fields"].items():
        now, digits = new["fields"].get(k, (0, 0))
        if now < filled:
            yield f"{k} emptied in {filled - now} rows"
        elif digits < places:
            yield f"{k} rounded from {places} to {digits} decimals"


def output(event):
    out = event.get("tool_response")
    if isinstance(out, dict):
        out = out.get("stdout", json.dumps(out, sort_keys=True))
    return out if isinstance(out, str) else json.dumps(out)


def extra(root, p, event, cmd, past, row):
    """Return warnings. Facts needed by later calls are added to row."""
    kind, tool = event["hook_event_name"], event.get("tool_name", "")
    done = kind == "PostToolUse" and not event.get("unfinished")
    args = event.get("tool_input", {})
    warn = []

    required = p.get("required_text", {})
    if ("data" in p or required) and kind != "Stop":
        seen = {}
        for r in past:
            seen.update(r.get("data", {}))
        row["data"] = {}
        for name in dict.fromkeys([*p.get("data", []), *required]):
            path = root / name
            if name in required and not path.resolve().is_relative_to(root):
                warn.append(f"7 data: {name} outside project, skipped")
                continue
            old = seen.get(name)
            if not path.is_file():
                if old and not old.get("gone"):
                    warn.append(f"7 data: {name} was removed")
                    row["data"][name] = dict(old, gone=True, stamp=None)
                continue
            try:
                stat = path.stat()
            except OSError:
                warn.append(f"7 data: {name} unavailable")
                continue
            stamp = [stat.st_mtime_ns, stat.st_size]
            if old and old["stamp"] == stamp:
                continue
            try:
                new = summary(path, required.get(name, ()))
            except (ValueError, OSError, csv.Error):
                warn.append(f"7 data: {name} can no longer be parsed" if old else f"7 data: {name} cannot be parsed")
                row["data"][name] = dict(old or dict(rows=0, fields={}), stamp=stamp)
                continue
            warn += [f"7 data: {name}, {x}" for x in check_text(old, new)]
            if old:
                warn += [f"7 data: {name}, {x}" for x in damage(old, new)]
            row["data"][name] = dict(new, stamp=stamp)

    rule = p.get("same")
    if rule and done and re.search(rule["pattern"], cmd):
        row["values"] = [m[1] if m.re.groups else m[0] for m in re.finditer(rule["value"], output(event))][-rule["times"]:]
        values = [v for r in past for v in r.get("values", [])] + row["values"]
        tail = values[-rule["times"]:]
        if row["values"] and len(tail) == rule["times"] and len(set(tail)) == 1:
            warn.append(f"8 same: the last {rule['times']} results are all {tail[0]}")

    if "answers" in p and kind == "PreToolUse":
        scorer = p.get("scorer", {}).get("file")
        if not (scorer and Path(scorer).name in cmd):
            used = args.get("file_path")
            for name in p["answers"]:
                if (re.search(r"(?<![\w.-])" + re.escape(name) + r"(?![\w-])", cmd)
                        or used and (Path(event["cwd"]) / used).resolve() == (root / name).resolve()):
                    warn.append(f"9 answers: this call opens {name}, which holds reference answers")

    if kind == "PreToolUse":
        for pattern in p.get("watch_commands", []):
            if re.search(pattern, cmd):
                warn.append(f"10 watch: command matches {pattern}, confirm it is intended")

    message = event.get("last_assistant_message") or ""
    rule = p.get("conclusion")
    if rule and kind == "Stop":
        found = [m[1] if m.re.groups else m[0] for m in re.finditer(rule["pattern"], message)]
        if found:
            row["conclusion"] = found[-1]
            said = [r["conclusion"] for r in past if "conclusion" in r] + [found[-1]]
            flips = sum(a != b for a, b in zip(said, said[1:]))
            if flips >= rule["changes"] and said[-1] != said[-2]:
                warn.append(f"11 conclusion: changed {flips} times in this session, now {found[-1]}")

    if p.get("no_impact"):
        if done and tool in EDITS:
            row["touched"] = True
        elif done and tool == "Bash" and any(
                re.search(x, cmd) for x in [p.get("test", TEST)] + [b["pattern"] for b in p.get("budgets", [])]):
            row["touched"] = False
        last = next((r["touched"] for r in reversed(past) if "touched" in r), False)
        if kind == "Stop" and last and any(not NEGATED.search(message[:m.start()]) for m in NO_IMPACT.finditer(message)):
            warn.append("12 no impact: the message says a change has no effect, but nothing was run after the last edit")

    rule = p.get("rerun")
    if rule and done and re.search(rule["pattern"], cmd):
        name, out = short(cmd), short(output(event))
        row["ran"] = [name, out]
        earlier = [r["ran"][1] for r in past if r.get("ran", [None])[0] == name]
        if earlier and earlier[-1] != out:
            warn.append("13 rerun: the output differs from the last run of the same command")
        elif not earlier and int(short(str(event.get("tool_use_id"))), 16) / 16**16 < rule["rate"]:
            warn.append("13 rerun: picked for a spot check, run the same command again and compare")
    return warn


def problems(p):
    out, patterns = [], list(p.get("watch_commands", []))
    required = p.get("required_text", {})
    if not isinstance(required, dict):
        out.append("required_text needs a map of file names to field lists")
    else:
        for name, keys in required.items():
            if (Path(name).is_absolute() or ".." in Path(name).parts
                    or Path(name).suffix not in (".json", ".jsonl", ".csv")
                    or not isinstance(keys, list) or not keys
                    or not all(isinstance(k, str) and all(k.split(".")) for k in keys)):
                out.append("required_text needs relative CSV/JSON/JSONL files and nonempty dotted fields")
    for key, need in NEED.items():
        if key in p:
            if need - set(p[key]):
                out.append(f"{key} needs " + ", ".join(sorted(need - set(p[key]))))
            patterns += [p[key].get("pattern", ""), p[key].get("value", "")]
    return out, patterns
