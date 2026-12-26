# silent-deviation

Local checks for Claude Code, Codex, Antigravity and [DeepSeek Harness (DSH)](docs/dsh.md). Catch missing fields, shrinking text and premature scale-ups while a coding agent works. Rules run locally without a model call. Your agent host may forward warnings to its model.

**v0.5.0 trial** · [Report a catch, false alarm or miss](https://github.com/Yiminnn/silent-deviation-plugin/issues/new?template=feedback.yml) · [Previous version](https://github.com/Yiminnn/silent-deviation-plugin/tree/v0.4.0)

## Try it

No agent or API key needed. Run the synthetic demo with Python 3.9+ on Linux or macOS.

```sh
git clone --branch v0.5.0 https://github.com/Yiminnn/silent-deviation-plugin.git
cd silent-deviation-plugin
python3 -B tests/demo_data.py
```

A new file omits a required field. The next write fixes it. The third shortens the text. The demo uses a temporary directory.

```text
WARN 7 data: out/comments.jsonl, review.text missing, blank or non-text in 1 record(s)
PASS
WARN 7 data: out/comments.jsonl, review.text shortened from 11 to 4 total characters
```

To try this with an agent, [install for your host](#install) and add this rule to your project's `silent-deviation.json`. Change the file and field names to match your own schema.

```json
{
  "mode": "warn",
  "required_text": {"out/comments.jsonl": ["review.text"]}
}
```

Use small UTF-8 JSON records (an object or list), JSONL objects or CSV with headers. Dots traverse objects. Each record must have nonblank text. The first observed file is checked even without a baseline. Later observations in the same session also check total characters per field, row counts and top-level field changes. Use the original `data` rule for a JSON dictionary keyed by record ID.

**Limits** These checks only warn, even in block mode. They cannot recover data, establish intent or detect a file that was never created. They can miss shortened text on the first write, changes between observations, equal-length replacements or losses offset by growth elsewhere. Intentional edits can trigger alerts. Review diffs against trusted originals.

**Would a change affect the decision?** The optional [two-candidate calculator](decision_audit/README.md) compares reviewed operations with the original scoring rule. Run `python3 -B decision_audit/demo.py new-demo` with Python 3.10+ and a fresh output path. The three invented examples show A changing to B, A becoming a tie, and A remaining A. This calculator takes independently reviewed inputs. It does not automatically interpret hook logs. These examples give no estimate of real-world accuracy.

![A 200-item run is refused until a small pilot has run and the scorer has been tested](docs/demo.gif)

*Example with a broken scorer, in `block` mode. The first message is shortened.*

![Flow: each tool call is checked against the rules and the evidence so far, then runs or gets a warning or a block](docs/flow.png)

## Install

**DeepSeek Harness (DSH)** follows the [bridge setup](docs/dsh.md). Use a manual project policy. For the other three hosts, follow the steps below.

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
| Required text | Missing or blank text, or a drop in total characters | `"required_text": {"out/comments.jsonl":["review.text"]}` |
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

Please [open an issue](https://github.com/Yiminnn/silent-deviation-plugin/issues/new?template=feedback.yml) with the rule, what the command was meant to do, and whether the alert was right. Remove anything private first.

## Development

```sh
python3 -B tests/demo.py
python3 -B -m unittest discover -s tests
python3 -B -m unittest discover -s decision_audit
```

MIT license.
