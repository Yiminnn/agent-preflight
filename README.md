# silent-deviation

A plugin for Claude Code, Codex and Antigravity that catches a coding agent scaling up before its setup has been checked. It runs fixed rules around each tool call. It never calls a model, and sends nothing anywhere.

> Early version for trial use. By default it only warns.

![A 200-item run is refused until a small pilot has run and the scorer has been tested](docs/demo.gif)

*Example with a broken scorer, in `block` mode. The first message is shortened.*

![Flow: each tool call is checked against the rules and the evidence so far, then runs or gets a warning or a block](docs/flow.png)

## Install

**Claude Code** (inside a session, then restart)

```
/plugin marketplace add Yiminnn/silent-deviation-plugin
/plugin install silent-deviation@silent-deviation
```

**Codex** (then open `/hooks` in a session and trust the silent-deviation hooks, they do not run before that)

```sh
codex plugin marketplace add Yiminnn/silent-deviation-plugin
codex plugin add silent-deviation@silent-deviation
```

**Antigravity**

```sh
agy plugin install https://github.com/Yiminnn/silent-deviation-plugin
```

Then open your project and ask the agent: *use the silent-deviation init skill* (`/silent-deviation:init` in Claude Code). It reads the project, proposes rules and writes `silent-deviation.json` after you confirm. A project without that file is left alone.

Needs Python 3.9+ on Linux or macOS.

## Rules

These four are used as soon as you fill in their keys.

| Rule | What it catches | Key in `silent-deviation.json` |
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
- `success` (optional, inside a budget): a regular expression the pilot's output must contain to count.
- `good` and `bad` must print `true` and `false`. The agent runs them, the plugin only watches the result.

Check a file from a clone of this repository with `python3 hook.py --check silent-deviation.json`.

## Optional checks

Off until you add the key. They only warn, except `failure`, which in `block` mode also stops scaling up.

| Check | What it flags | Key |
|---|---|---|
| Data | A declared JSON, JSONL or CSV file lost rows, had a field emptied, or had numbers rounded | `"data": ["points.json"]` |
| Same result | The last few results are all identical, for example every score is 0 | `"same": {"pattern": "run_eval", "value": "score (\\S+)", "times": 5}` |
| Answers | A command or file tool opens reference answers. Commands that name the scorer file are fine | `"answers": ["data/answers.json"]` |
| Watch | Commands to look at twice | `"watch_commands": ["docker network"]` |
| Rerun | Picks a share of runs for a repeat, and flags a repeat whose output differs. Only for deterministic commands | `"rerun": {"pattern": "run_eval", "rate": 0.1}` |
| Conclusion | The stated conclusion keeps changing | `"conclusion": {"pattern": "best: (\\w+)", "changes": 2}` |
| No impact | "This does not affect the result" when no test or budgeted command ran after the last edit | `"no_impact": true` |
| Failure rate | A tool that mostly fails or returns nothing | `"failure": {"minimum": 8, "rate": 0.5}` |
| Report | Protected files changed but not named in the final message, or a test claim with no passing run since | `"protected": ["data/points.json"]`, `"test": "pytest"` |

## How well tested

- **The four rules above** pass synthetic cases and worked in short live sessions in all three agents. Their false alarm rate in daily use is not known yet.
- **Failure rate and Report** raise many false alarms. In a replay of one user's past sessions, 15 alerts from each were sampled and labeled by a model, without human review. 4 of 15 failure alerts and 1 of 15 report alerts were real.
- **The other optional checks** pass synthetic cases only. How often they are right on real work has not been measured.

## Limits

- **Not a security boundary.** The agent can edit `silent-deviation.json`, or get around a pattern with a script or a shell variable.
- It reads literal commands. A model or path set inside a script is not seen, unless the JSON file is listed in `configs`.
- If a rule fails to run, the call goes ahead and you see a short notice.
- **Codex** does not tell hooks whether a shell command failed. The plugin looks for common error text instead. Set `success` in the budget to be exact.
- **Antigravity** shows warnings to the agent, above the command output, and not directly to you. Conclusion, No impact and Report do not run there, because its hooks do not receive the final message.
- Logs stay on your machine, in the plugin's data directory (`~/.claude/plugins/data/`, `~/.codex/plugins/data/`, or `~/.local/state/silent-deviation/` for Antigravity). They hold session ids, rule messages, names of declared files and fields, and the values captured by `same` and `conclusion`.

## Feedback

Please open an issue with the rule, what the command was meant to do, and whether the alert was right. Remove anything private first.

## Development

```sh
python3 -B tests/demo.py
python3 -B tests/test_plugin.py
```

MIT license.
