# preflight

A Claude Code plugin that catches an agent scaling up before its setup has been checked. It runs fixed rules around each tool call. It never calls a model, and sends nothing anywhere.

> Early version for trial use. By default it only warns.

## Install

In Claude Code:

```
/plugin marketplace add Yiminnn/agent-preflight
/plugin install preflight@agent-preflight
```

Restart Claude Code, open your project and run `/preflight:init`. It reads the project, proposes rules and writes `preflight.json` after you confirm. A project without that file is left alone.

Needs Python 3.9+ on Linux or macOS. While the repository is private, you need to be a collaborator and have GitHub access set up in git.

## Rules

| Rule | What it catches | Key in `preflight.json` |
|---|---|---|
| Budget | A large batch before a small pilot has succeeded, or more jobs than the cap allows in a time window | `budgets` |
| Model | A command or JSON config that names a model you did not declare | `models`, `configs` |
| Path | Writes outside the allowed directories, denied commands and hosts | `writes`, `deny_commands`, `deny_hosts` |
| Scorer | Scaling up before the scorer has accepted a known-correct answer and rejected a known-wrong one. Editing the scorer resets this | `scorer` |

`scorer` is checked when a command matched by `budgets` goes above the pilot size, so it needs a budget too.

## Example

```json
{
  "mode": "warn",
  "budgets": [
    {"pattern": "run_eval\\.py .*--n (?P<n>[0-9]+)", "pilot": 5, "cap": 500, "seconds": 86400}
  ],
  "models": ["claude-haiku-5-5"],
  "writes": ["results", "/tmp"],
  "deny_hosts": ["prod.example.com"],
  "scorer": {
    "file": "score.py",
    "good": "python3 score.py tests/known_good.json",
    "bad": "python3 score.py tests/known_bad.json"
  }
}
```

- `mode`: `warn` shows a message to you and the agent. `block` refuses the call and tells the agent why.
- `pattern`: a Python regular expression. The group `n` is the job count. Without it, each match counts as one.
- `pilot`: the largest size allowed before a run of that size or smaller succeeds in the session.
- `cap`: total per `seconds`, across sessions in the project.
- `good` and `bad` must print `true` and `false`. The agent runs them, the plugin only watches the result.

Check a file from a clone of this repository with `python3 hook.py --check preflight.json`.

## Off by default

Two more rules exist. In a replay of one user's past sessions, 15 alerts from each were sampled and labeled by a model, without human review. 4 of 15 failure alerts and 1 of 15 report alerts were real, so expect false alarms.

- `failure`: `{"minimum": 8, "rate": 0.5}` flags a tool that mostly fails or returns nothing.
- `protected` and `test`: lists files that changed without being named in the final message, and test claims with no passing run since the last such change.

The four main rules have been tested on synthetic cases and a short live session. Their false alarm rate in daily use is not known yet.

## Limits

- **Not a security boundary.** The agent can edit `preflight.json`, or get around a pattern with a script or a shell variable.
- It reads literal commands. A model or path set inside a script is not seen, unless the JSON file is listed in `configs`.
- If a rule fails to run, the call goes ahead and you see a short notice.
- Logs stay on your machine in the plugin's data directory under `~/.claude/plugins/data/`. They hold session ids, protected file names and rule messages, which can include paths, hosts and model names.

## Feedback

Please open an issue with the rule, what the command was meant to do, and whether the alert was right. Remove anything private first.

## Development

```sh
python3 -B tests/demo.py
python3 -B tests/test_plugin.py
```

MIT license.
