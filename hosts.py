"""Translate DSH, Codex and Antigravity hook events to the Claude Code shape, and replies back."""
import os
import re
from pathlib import Path

TOOLS = {"run_command": "Bash", "write_file": "Write", "edit_file": "Edit"}
ARGS = {"CommandLine": "command", "Path": "file_path", "Content": "content",
        "Target": "old_string", "Replacement": "new_string"}
PATCHED = re.compile(r"^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+?)\s*$", re.M)
EXITED = re.compile(r"Command exited with code (-?\d+)\.\s*(?:Command output:\n)?")
# Codex does not pass the exit code of a shell command to hooks.
# ponytail: common shell and Python errors only, set "success" in a budget to be exact
FAILED = re.compile(r"Traceback \(most recent call last\)|command not found|No such file or directory|Permission denied")


def host(event):
    if "hookEventName" in event:
        return "antigravity"
    return "codex" if "turn_id" in event else "claude"


def project(event, name):
    """The project root. Variables inherited from another agent's shell are not trusted."""
    if name in ("claude", "dsh"):
        return Path(os.environ["CLAUDE_PROJECT_DIR"]).resolve()
    start = Path(event["cwd"] or ".").resolve()
    return next((d for d in (start, *start.parents) if (d / "silent-deviation.json").is_file()), start)


def data_dir(name):
    chosen = os.environ.get("SILENT_DEVIATION_DATA")
    if not chosen and name != "antigravity":
        chosen = os.environ.get("PLUGIN_DATA" if name == "codex" else "CLAUDE_PLUGIN_DATA")
    return Path(chosen or Path.home() / ".local/state/silent-deviation").resolve()


def normalize(event, name):
    if name == "dsh":
        tool = event.get("tool_name", "")
        mapped = {"bash": "Bash", "write": "Write", "edit": "Edit", "read": "Read"}
        event = dict(event, tool_name=mapped.get(tool, tool), repeat_warnings=True)
        name = "codex"  # same text-only shell failure heuristic
    if name == "codex":
        if event.get("tool_name") == "apply_patch":
            patch = event["tool_input"].get("command", "")
            return dict(event, tool_name="Edit", tool_input={"file_paths": PATCHED.findall(patch)})
        if (event["hook_event_name"] == "PostToolUse" and event.get("tool_name") == "Bash"
                and FAILED.search(str(event.get("tool_response")))):
            return dict(event, hook_event_name="PostToolUseFailure")
        return event
    if name != "antigravity":
        return event
    call = event.get("toolCall") or {}
    raw = call.get("args") or {}
    out = dict(hook_event_name=event["hookEventName"], cwd=raw.get("Cwd") or event["cwd"],
               session_id=event.get("rootConversationId") or event["conversationId"],
               agent_id=event["conversationId"], tool_use_id=call.get("id"),
               tool_name=TOOLS.get(call.get("name"), call.get("name", "")),
               tool_input={ARGS.get(k, k): v for k, v in raw.items()},
               repeat_warnings=True)  # a reason on an allowed call is not shown to anyone
    if out["hook_event_name"] == "PostToolUse":
        text = event.get("result") or ""
        code = EXITED.match(text)
        out["tool_response"] = text[code.end():] if code else text
        if event.get("error") or (code and code[1] != "0"):
            out["hook_event_name"] = "PostToolUseFailure"
        out["unfinished"] = out["tool_name"] == "Bash" and not code
    return out


def respond(reply, name, event):
    """Map replies to the fields each host consumes."""
    if name == "dsh" and "hookSpecificOutput" in reply:
        return {"hookSpecificOutput": reply["hookSpecificOutput"]}
    if name != "antigravity" or not reply:
        return reply
    text = reply.get("systemMessage", "")
    kind = event["hookEventName"]
    if kind == "PreToolUse":
        denied = reply.get("hookSpecificOutput", {}).get("permissionDecisionReason")
        return {"decision": "deny", "reason": "silent-deviation " + denied} if denied else {"decision": "allow", "reason": text}
    if kind == "PostToolUse" and text:
        return {"overwriteResult": text + "\n\n" + (event.get("result") or "")}
    return {}
